# Tests for the perception-bridge API: the development notes §2,
# §6.2 (event-log fold) and §6.3 (counterfactual search).
#
# Every test here pins a bridge-facing guarantee of src/crsim/bridge.py. The
# engine itself (src/crsim/battle.py) is unchanged; these tests are the contract
# the vision stack builds against.

import hashlib
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim import state as S
from crsim.battle import Battle

HOG_DECK = ("HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton", "Cannon",
            "FireballSpell", "LogProjectileRolling")


def tower(bridge, team, side):
    for unit in bridge.battle.units:
        if unit.side != team:
            continue
        if side == "king" and unit.kind == "king":
            return unit
        if side != "king" and unit.kind == "princess" and unit.slot == side:
            return unit
    return None


class InjectionTest(unittest.TestCase):
    """§2.1 — inject both teams, arbitrary elapsed deploy time."""

    def test_inject_places_a_body_for_either_team(self):
        b = B.Bridge()
        left = b.inject(0, "Knight", 5000, 9000)
        right = b.inject(1, "Knight", 5000, 23000)
        self.assertIsNotNone(left)
        self.assertIsNotNone(right)
        units = [u for u in b.battle.units if u.card == "Knight"]
        self.assertEqual(sorted(u.side for u in units), [0, 1])
        self.assertEqual({u.id for u in units}, {left, right})

    def test_inject_accepts_a_numeric_card_id(self):
        b = B.Bridge()
        knight_id = B.card_id("Knight")
        self.assertIsInstance(knight_id, int)
        unit_id = b.inject(0, knight_id, 5000, 9000)
        unit = [u for u in b.battle.units if u.id == unit_id][0]
        self.assertEqual(unit.card, "Knight")

    def test_inject_honours_elapsed_deploy_ticks(self):
        """A unit injected with its elapsed deploy time is deploy-ready at once."""
        fresh = B.Bridge()
        fresh.inject(0, "Knight", 3500, 24000, deploy_ticks=0)
        ready = B.Bridge()
        ready.inject(0, "Knight", 3500, 24000, deploy_ticks=20)
        fresh_unit = [u for u in fresh.battle.units if u.card == "Knight"][0]
        ready_unit = [u for u in ready.battle.units if u.card == "Knight"][0]
        self.assertEqual(fresh_unit.entity.state, S.DEPLOYING)
        self.assertGreater(fresh_unit.deploy_countdown, 0)
        self.assertNotEqual(ready_unit.entity.state, S.DEPLOYING)
        self.assertEqual(ready_unit.deploy_countdown, 0)

    def test_reinjecting_a_mid_walk_unit_does_not_reset_its_deploy(self):
        """Acceptance 3: re-injecting a visible unit keeps its elapsed deploy state."""
        b = B.Bridge()
        unit_id = b.inject(0, "Knight", 9000, 19000, deploy_ticks=20)
        b.step(5)
        unit = [u for u in b.battle.units if u.id == unit_id][0]
        moved = (unit.entity.x, unit.entity.y)
        self.assertNotEqual(moved, (9000, 19000))  # it is walking
        again = b.inject(0, "Knight", unit.entity.x, unit.entity.y, deploy_ticks=25)
        self.assertEqual(again, unit_id)  # updated in place, not duplicated
        self.assertEqual(len([u for u in b.battle.units if u.card == "Knight"]), 1)
        self.assertEqual(unit.deploy_countdown, 0)
        self.assertNotEqual(unit.entity.state, S.DEPLOYING)

    def test_the_deploy_subsidy_is_measurable(self):
        """A unit that loses its elapsed deploy time deals less tower damage in a
        fixed window than one that keeps it. This is the §2.1 failure mode."""
        def damage(deploy_ticks):
            b = B.Bridge(levels=(11, 11), king_levels=(11, 11))
            b.step(1)
            # Already inside the tower's reach, so only the deploy delay differs.
            b.inject(0, "Knight", 3500, 25000, deploy_ticks=deploy_ticks)
            start = tower(b, 1, "left").hp.hit_points
            b.step(60)
            end = tower(b, 1, "left")
            return start - (end.hp.hit_points if end and not end.dead else 0)

        keeps = damage(20)
        resets = damage(0)
        self.assertGreater(keeps, resets,
                           "an already-deployed unit must out-damage one whose deploy restarts")


class CardLevelInjectionTest(unittest.TestCase):
    """§2.1 — per-card levels survive every way a card can be spelled.

    `card_levels` is keyed by the gamedata card name, while `inject` accepts a
    numeric id, a display alias or the resolved body row.  The lookup tries the
    caller's spelling, the resolved row and an alias spelling before the side
    default, and `observation()` publishes the resulting level.
    """

    LEVELS = ({"GoblinHut": 5}, {})

    def test_inject_honours_card_levels_for_name_id_and_row(self):
        for argument in ("GoblinHut", B.card_id("GoblinHut"), "GoblinHut_Rework"):
            with self.subTest(argument=argument):
                b = B.Bridge(levels=(11, 11), card_levels=self.LEVELS)
                unit_id = b.inject(0, argument, 5000, 9000)
                unit = [u for u in b.battle.units if u.id == unit_id][0]
                self.assertEqual((unit.level, unit.hp.maximum), (5, 673))
                row = [u for u in b.observation()["units"]
                       if u["unit_id"] == unit_id][0]
                self.assertEqual(set(row), B.UNIT_KEYS)
                self.assertEqual((row["level"], row["max"]), (5, 673))

    def test_the_default_level_is_the_side_default_everywhere(self):
        for argument in ("GoblinHut", B.card_id("GoblinHut")):
            with self.subTest(argument=argument):
                b = B.Bridge()
                b.inject(0, argument, 5000, 9000)
                unit = [u for u in b.battle.units
                        if u.row == "GoblinHut_Rework"][0]
                self.assertEqual((unit.level, unit.hp.maximum), (11, 1180))

    def test_play_card_honours_card_levels_for_alias_and_row(self):
        for spelling in ("GoblinHut", "Goblin Hut", "GoblinHut_Rework"):
            with self.subTest(spelling=spelling):
                battle = Battle(decks=(("GoblinHut",) * 8, ("Knight",) * 8),
                                levels=(11, 11), card_levels=self.LEVELS)
                battle.sides[0].elixir = 100000
                battle.sides[0].hand.slots[0] = battle._deck_index(0, "GoblinHut")
                before = {unit.id for unit in battle.units}
                self.assertTrue(battle.play_card(0, spelling, 5000, 9000))
                battle.step()
                unit = [u for u in battle.units if u.id not in before][0]
                self.assertEqual((unit.level, unit.hp.maximum), (5, 673))


class StepModeTest(unittest.TestCase):
    """§2.2 — stepping runs no built-in opponent."""

    def test_stepping_places_no_units(self):
        b = B.Bridge()
        before = len([u for u in b.battle.units if u.kind not in ("king", "princess")])
        b.step(100)
        after = len([u for u in b.battle.units if u.kind not in ("king", "princess")])
        self.assertEqual(before, 0)
        self.assertEqual(after, 0)

    def test_stepping_does_not_spend_elixir(self):
        b = B.Bridge()
        b.step(100)
        self.assertEqual(b.battle.sides[0].spent, 0)
        self.assertEqual(b.battle.sides[1].spent, 0)


class HandTest(unittest.TestCase):
    """§2.3 / §2.4 — a hand can be forced, refused and read back."""

    def test_set_hand_then_get_hand_round_trips(self):
        b = B.Bridge()
        wanted = ["Knight", "Musketeer", "Cannon", "Skeleton"]
        self.assertTrue(b.set_hand(0, wanted))
        self.assertEqual(sorted(b.get_hand(0)), sorted(wanted))

    def test_set_hand_refuses_a_card_not_in_the_deck(self):
        b = B.Bridge()
        before = list(b.get_hand(0))
        self.assertFalse(b.set_hand(0, ["Knight", "Musketeer", "Giant", "Skeleton"]))
        self.assertEqual(b.get_hand(0), before)

    def test_set_hand_refuses_the_same_card_twice(self):
        b = B.Bridge()
        self.assertFalse(b.set_hand(0, ["Knight", "Knight", "Cannon", "Skeleton"]))

    def test_queue_keeps_the_remaining_deck(self):
        b = B.Bridge()
        self.assertTrue(b.set_hand(0, ["Knight", "Musketeer", "Cannon", "Skeleton"]))
        self.assertEqual(len(b.get_queue(0)), 4)  # eight-card deck, four in hand


class NotePlayedCardTest(unittest.TestCase):
    """§2.5 — record a play without placing a body."""

    def test_note_played_card_cycles_the_hand_and_spawns_nothing(self):
        b = B.Bridge()
        b.set_hand(0, ["Knight", "Musketeer", "Cannon", "Skeleton"])
        before = list(b.get_hand(0))
        troops_before = len([u for u in b.battle.units if u.kind not in ("king", "princess")])
        self.assertTrue(b.note_played_card(0, "Knight"))
        troops_after = len([u for u in b.battle.units if u.kind not in ("king", "princess")])
        self.assertEqual(len(b.get_hand(0)), 4)
        self.assertNotEqual(b.get_hand(0), before)
        self.assertEqual(troops_before, troops_after)
        self.assertGreater(b.battle.sides[0].spent, 0)


class TowerHpTest(unittest.TestCase):
    """§2.6 — set fractions, refuse <= 0, destroy through the engine."""

    def test_set_tower_hp_refuses_zero_and_negative(self):
        b = B.Bridge()
        with self.assertRaises(ValueError):
            b.set_tower_hp(1, "left", 0.0)
        with self.assertRaises(ValueError):
            b.set_tower_hp(1, "left", -0.5)
        with self.assertRaises(ValueError):
            b.set_tower_hp(1, "left", 1.5)

    def test_set_tower_hp_sets_a_fraction(self):
        b = B.Bridge()
        before = tower(b, 1, "left").hp.maximum
        self.assertTrue(b.set_tower_hp(1, "left", 0.5))
        after = tower(b, 1, "left").hp.hit_points
        self.assertAlmostEqual(after / before, 0.5, delta=0.01)

    def test_destroy_tower_runs_the_death_path(self):
        """Destroying has side effects: a crown and King activation. Writing hp=0 directly does not."""
        b = B.Bridge()
        king = tower(b, 1, "king")
        self.assertTrue(king.hold_fire)
        self.assertEqual(b.battle.crowns(0), 0)
        self.assertTrue(b.destroy_tower(1, "left"))
        self.assertEqual(b.battle.crowns(0), 1)
        # The death path wakes the King: a 3300 ms activation delay starts now.
        self.assertEqual(king.activation_delay_ms, 3300)
        b.step(70)
        self.assertFalse(king.hold_fire, "the King must be live after its activation delay")


class ForkTest(unittest.TestCase):
    """§2.7 — snapshot and fork are cheap and bit-identical."""

    @staticmethod
    def _digest(bridge):
        snap = bridge.snapshot()
        blob = repr([
            snap["tick"],
            sorted((k, v["hp"]) for k, v in snap["towers"].items() if v),
            sorted((u["unit_id"], u["card"], u["team"], u["x"], u["y"], u["hp"])
                   for u in snap["units"]),
            snap["elixir"],
            {t: snap["hands"][t] for t in (0, 1)},
            {t: snap["queue"][t] for t in (0, 1)},
        ]).encode()
        return hashlib.sha256(blob).hexdigest()

    def test_a_fork_is_bit_identical(self):
        b = B.Bridge()
        b.inject(0, "Knight", 3500, 24000)
        b.step(20)
        self.assertEqual(self._digest(b), self._digest(b.fork()))

    def test_stepping_a_fork_does_not_touch_the_parent(self):
        b = B.Bridge()
        b.inject(0, "Knight", 3500, 24300)
        b.step(10)
        parent_before = self._digest(b)
        parent_tick = b.battle.tick
        child = b.fork()
        child.step(120)
        self.assertEqual(self._digest(b), parent_before)
        self.assertEqual(b.battle.tick, parent_tick)
        self.assertNotEqual(self._digest(child), parent_before)

    def test_a_fork_deals_damage_to_itself_only(self):
        b = B.Bridge()
        b.inject(0, "Knight", 3500, 24300, deploy_ticks=20)
        b.step(1)
        parent_hp = tower(b, 1, "left").hp.hit_points
        child = b.fork()
        child.step(200)
        child_hp = tower(child, 1, "left").hp.hit_points
        self.assertLess(child_hp, parent_hp)
        self.assertEqual(tower(b, 1, "left").hp.hit_points, parent_hp)

    def test_two_forks_stepped_identically_agree(self):
        b = B.Bridge()
        b.inject(0, "Knight", 3500, 24300, deploy_ticks=20)
        left, right = b.fork(), b.fork()
        left.step(150)
        right.step(150)
        self.assertEqual(self._digest(left), self._digest(right))


class SeedTest(unittest.TestCase):
    """§2.8 — seeds are deterministic and re-seeding is explicit."""

    def test_same_seed_identical_hands(self):
        a = B.Bridge(seed=7)
        b = B.Bridge(seed=7)
        self.assertEqual(a.get_hand(0), b.get_hand(0))
        self.assertEqual(a.get_hand(1), b.get_hand(1))
        self.assertEqual(a.battle.sides[0].elixir, b.battle.sides[0].elixir)

    def test_different_seed_diverges(self):
        same = B.Bridge(seed=7).get_hand(0)
        other = B.Bridge(seed=99).get_hand(0)
        self.assertNotEqual(same, other)

    def test_reseeding_after_a_step_is_refused(self):
        b = B.Bridge(seed=7)
        b.step(1)
        with self.assertRaises(RuntimeError):
            b.seed(9)


class ClockTest(unittest.TestCase):
    """§2.9 — absolute clock and phase control."""

    def test_set_clock_moves_the_tick_and_timeline(self):
        b = B.Bridge()
        b.set_clock(2400)  # 120 s
        self.assertEqual(b.battle.tick, 2400)
        self.assertEqual(b.battle.time_ms, 120000)
        self.assertEqual(b.phase(), 2)

    def test_set_clock_refuses_to_rewind(self):
        b = B.Bridge()
        b.set_clock(100)
        with self.assertRaises(ValueError):
            b.set_clock(50)

    def test_phase_changes_elixir_rate(self):
        def elixir_gained(phase):
            b = B.Bridge()
            b.set_phase(phase)
            before = b.battle.sides[0].elixir
            b.step(20)
            return b.battle.sides[0].elixir - before

        one, two, three = elixir_gained(1), elixir_gained(2), elixir_gained(3)
        self.assertLess(one, two)
        self.assertLess(two, three)

    def test_phase_cannot_be_lowered(self):
        b = B.Bridge()
        b.set_phase(3)
        with self.assertRaises(ValueError):
            b.set_phase(1)


class EventBusTest(unittest.TestCase):
    """§2.10 — damage and kills are readable."""

    def test_tower_damage_is_reported(self):
        b = B.Bridge()
        b.inject(0, "Knight", 3500, 24300, deploy_ticks=20)
        b.step(120)
        events = b.drain_events()
        tower_hits = [e for e in events if e["kind"] == "tower_damage"]
        self.assertTrue(tower_hits, "a Knight next to a tower must produce tower_damage events")
        self.assertEqual(tower_hits[0]["team"], 1)
        self.assertEqual(tower_hits[0]["side"], "left")
        self.assertGreater(tower_hits[0]["amount"], 0)

    def test_draining_clears_the_bus(self):
        b = B.Bridge()
        b.inject(0, "Knight", 3500, 24300, deploy_ticks=20)
        b.step(120)
        self.assertTrue(b.drain_events())
        self.assertEqual(b.drain_events(), [])


class ObservationTest(unittest.TestCase):
    """§2.11 — one observation reader."""

    def test_observation_matches_snapshot(self):
        b = B.Bridge()
        b.inject(0, "Knight", 3500, 24300)
        b.step(3)
        self.assertEqual(b.observation(), b.snapshot())

    def test_snapshot_has_fractions_and_absolutes(self):
        b = B.Bridge()
        snap = b.snapshot()
        for key, value in snap["towers"].items():
            if value is None:
                continue
            self.assertIn("fraction", value)
            self.assertIn("hp", value)
            self.assertAlmostEqual(value["fraction"], value["hp"] / value["max"], delta=1e-9)


def _scanned_card_id(card):
    """card_id as it was before the precomputed alias table (bridge-perf): two
    scans of every shipped name, resolving each one. The reference the fast path
    must agree with."""
    from crsim.card_data_all import resolve
    if isinstance(card, int):
        return B.card_id(card)
    if card in B._CARD_IDS_BY_NAME:
        return B._CARD_IDS_BY_NAME[card]
    # 2026-12-01 (bridge-contract, CARD_COMPLETENESS bridge-tools): a display
    # name or key that is not itself a stats row names its shipped card first
    # ("Goblin Gang" -> 26000041, was the Goblin body's 26000002).
    if type(card) is str and not B._is_row(card):
        from crsim import card_aliases
        shipped = card_aliases.shipped_card(card)
        if shipped in B._CARD_IDS_BY_NAME:
            return B._CARD_IDS_BY_NAME[shipped]
    name = resolve(card)
    if name in B._CARD_IDS_BY_NAME:
        return B._CARD_IDS_BY_NAME[name]
    for candidate, row in B._CARD_IDS_BY_NAME.items():
        if resolve(candidate) == name:
            return row
    raise KeyError(card)


class CardIdTableTest(unittest.TestCase):
    """Bridge.step / snapshot ask the card id of every unit on every tick; the
    alias fallback is a precomputed table and _safe_card_id memoises. Same
    answers as the scan for every spelling the engine and the tables know."""

    def test_the_table_answers_what_the_scan_answered(self):
        from crsim.card_data_all import (ALIASES, CARDS as ALL_CARDS, HERO_FORMS, OVERRIDES,
                                         PROJECTILES, SPELLS)
        B._load_card_ids()
        spellings = (set(ALIASES) | set(ALIASES.values()) | set(ALL_CARDS) | set(OVERRIDES)
                     | set(HERO_FORMS) | set(PROJECTILES) | set(SPELLS)
                     | set(B._CARD_IDS_BY_NAME) | {"KingTower", "PrincessTower", "nope", ""})
        checked = 0
        for card in sorted(spellings):
            try:
                expected = _scanned_card_id(card)
            except KeyError:
                expected = None
            self.assertEqual(B._safe_card_id(card), expected, card)
            self.assertEqual(B._safe_card_id(card), expected, card)  # memoised answer
            checked += 1
        self.assertGreater(checked, 500)

    def test_a_tower_row_is_none_and_an_int_id_is_itself(self):
        self.assertIsNone(B._safe_card_id("KingTower"))
        self.assertEqual(B._safe_card_id(26000000), 26000000)
        self.assertIsNone(B._safe_card_id(1))
        self.assertEqual(B.card_id("Knight"), 26000000)


class ReplayFromSeedTest(unittest.TestCase):
    """§6.2 — folding an event log twice is bit-identical."""

    EVENTS = [
        {"tick": 10, "team": 0, "card_id": "Knight", "tile": (3500.0, 24000.0)},
        {"tick": 10, "team": 1, "card_id": "Musketeer", "tile": (5000.0, 8000.0)},
        {"tick": 40, "team": 0, "card": "HogRider", "tile": (14500.0, 24000.0)},
    ]

    @staticmethod
    def _digest(bridge):
        return ForkTest._digest(bridge)

    def test_folding_twice_is_identical(self):
        first = B.replay_from_seed(self.EVENTS, seed=11)
        second = B.replay_from_seed(self.EVENTS, seed=11)
        self.assertEqual(self._digest(first), self._digest(second))
        self.assertEqual(first.snapshot()["units"], second.snapshot()["units"])

    def test_the_fold_advances_the_clock_to_the_last_event(self):
        bridge = B.replay_from_seed(self.EVENTS, seed=11)
        self.assertEqual(bridge.battle.tick, 40)

    def test_a_different_seed_folds_differently(self):
        a = B.replay_from_seed(self.EVENTS, seed=11)
        b = B.replay_from_seed(self.EVENTS, seed=12)
        self.assertNotEqual(self._digest(a), self._digest(b))

    def test_events_are_placed_where_the_log_says(self):
        bridge = B.replay_from_seed(self.EVENTS, seed=11)
        hogs = [u for u in bridge.snapshot()["units"] if u["card"] == "HogRider"]
        self.assertEqual(len(hogs), 1)
        self.assertEqual((hogs[0]["x"], hogs[0]["y"]), (14500, 24000))

    def test_stop_tick_truncates_the_fold(self):
        bridge = B.replay_from_seed(self.EVENTS, seed=11, stop_tick=20)
        self.assertEqual(bridge.battle.tick, 20)
        self.assertFalse([u for u in bridge.snapshot()["units"] if u["card"] == "HogRider"])


class CounterfactualTest(unittest.TestCase):
    """§6.3 — find the single event edit that best explains an observed frame."""

    def test_the_search_recovers_the_true_edit(self):
        truth = [
            {"tick": 10, "team": 0, "card": "Knight", "tile": (3500.0, 24000.0)},
            {"tick": 30, "team": 0, "card": "Cannon", "tile": (5000.0, 20000.0)},
        ]
        observed = B.replay_from_seed(truth, seed=5).snapshot()

        # The log under test has the Cannon at the wrong place.
        wrong = [
            {"tick": 10, "team": 0, "card": "Knight", "tile": (3500.0, 24000.0)},
            {"tick": 30, "team": 0, "card": "Cannon", "tile": (11000.0, 12000.0)},
        ]
        alternatives = [(1, {"tick": 30, "team": 0, "card": "Cannon",
                             "tile": (5000.0, 20000.0)})]
        best, distance, results = B.counterfactual(observed, wrong, alternatives, seed=5)
        self.assertEqual(best, (1, alternatives[0][1]))

        # A control: the unedited log is strictly worse.
        unedited = B.replay_from_seed(wrong, seed=5).snapshot()
        self.assertGreater(B._snapshot_distance(observed, unedited), distance)

    def test_the_search_reports_every_candidate(self):
        observed = B.replay_from_seed([], seed=1).snapshot()
        events = [{"tick": 5, "team": 0, "card": "Knight", "tile": (3500.0, 24000.0)}]
        alternatives = [(0, None), (0, {"tick": 5, "team": 0, "card": "Knight",
                                        "tile": (3500.0, 20000.0)})]
        best, distance, results = B.counterfactual(observed, events, alternatives, seed=1)
        self.assertEqual(len(results), 2)
        self.assertIsNotNone(best)


if __name__ == "__main__":
    unittest.main()
