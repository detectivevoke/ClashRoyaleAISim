# The shared ability system (src/crsim/abilities.py): the development notes item 3,
# section 2.1. Real-game rules: every champion/hero ability is single-use per
# deployment since the 2026-08-04 balance update except Boss Bandit's (2 charges,
# 3000 ms cooldown); the cost is the shipped [ABILITY.*] row's ManaCost; the
# ability follows the newest copy of a re-deployed champion; one champion per deck.
# Run through tests/ability_harness.AbilityBattle, which installs the hooks that
# the development notes adds to Battle.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ability_harness import AbilityBattle, run, set_elixir, spawned  # noqa: E402

from crsim import abilities  # noqa: E402
from crsim import state as S  # noqa: E402

E = abilities.SCALE

# (card, ability row, ManaCost, CastTime, TriggerDelay, Cooldown, MaxCharges)
# from src/crsim/data/tables/csv_logic__characters__*.toml.
CHAMPIONS = (
    ("ArcherQueen", "ArcherQueenRapid", 1, 933, 200, 0, 1),
    ("GoldenKnight", "GoldenKnightChain", 1, 0, 0, 0, 1),
    ("SkeletonKing", "SkeletonKing", 2, 933, 500, 0, 1),
    ("MightyMiner", "MightyMinerLaneSwitch", 1, 933, 500, 0, 1),
    ("Monk", "Deflect", 1, 700, 700, 0, 1),
    ("LittlePrince", "ChampGuardianAbility", 3, 944, 50, 0, 1),
    ("goblinstein_doctor", "goblinstein_ability", 2, 933, 50, 0, 1),
    ("BossBandit", "BossBandit_ability", 1, 933, 200, 3000, 2),
)


def champion(card, side=0, x=9000, y=10000, foe=("Knight",) * 8):
    battle = AbilityBattle(decks=((card,) * 8, foe))
    unit = spawned(battle, side, card, x, y)
    battle.step()
    set_elixir(battle, side, 10)
    return battle, unit


class ShippedRowsTest(unittest.TestCase):
    def test_the_champion_rows_and_their_ability_columns(self):
        self.assertEqual(sorted(abilities.champion_rows()),
                         sorted(card for card, *_ in CHAMPIONS))
        for card, name, mana, cast, trigger, cooldown, charges in CHAMPIONS:
            row = abilities.ability_of_row(card)
            self.assertEqual((row.name, row.mana_cost, row.cast_ms, row.trigger_ms,
                              row.cooldown_ms, row.max_charges),
                             (name, mana, cast, trigger, cooldown, charges), card)

    def test_golden_knight_has_no_cooldown_and_refunds_until_delivered(self):
        # CONTENT_PLAN 2.0: the "13 s" cooldown is wrong; the row has no Cooldown.
        row = abilities.ability_row("GoldenKnightChain")
        self.assertEqual(row.cooldown_ms, 0)
        self.assertTrue(row.refund_until_delivered)

    def test_hero_rows_resolve_through_their_forms(self):
        self.assertEqual(abilities.ability_of_row("KnightHero").name, "Knight_hero_Ability")
        self.assertEqual(abilities.ability_of_row("MegaMinionHero").cooldown_ms, 1000)
        self.assertEqual(abilities.ability_of_row("BerserkerHero").refund_window_ms, 150)
        # No RefundWindow: the window is the TriggerDelay.
        self.assertEqual(abilities.ability_of_row("ArcherQueen").refund_window_ms, 200)


class PaymentAndChargesTest(unittest.TestCase):
    def test_golden_knight_pays_one_elixir_and_is_single_use(self):
        battle, knight = champion("GoldenKnight")
        set_elixir(battle, 0, 5)
        self.assertTrue(battle.activate_ability(knight.id))
        self.assertEqual(battle.sides[0].elixir, 4 * E)
        self.assertEqual(knight.ability_charges, 0)
        self.assertFalse(battle.activate_ability(knight.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.NO_CHARGES)
        self.assertEqual(battle.sides[0].elixir, 4 * E)

    def test_every_champion_activates_once_and_casts_for_its_cast_time(self):
        for card, name, mana, cast, trigger, cooldown, charges in CHAMPIONS:
            with self.subTest(card=card):
                battle, unit = champion(card)
                self.assertTrue(battle.activate_ability(unit.id))
                self.assertEqual(battle.sides[0].elixir, (10 - mana) * E)
                casting_ticks = 0
                for _ in range(40):
                    battle.step()
                    if unit.entity.state == S.CASTING:
                        casting_ticks += 1
                # A cast of N ms holds the unit for ceil(N / 50) steps:
                # AQ 933 -> 19, Monk 700 -> 14, Little Prince 944 -> 19.
                self.assertEqual(casting_ticks, -(-cast // 50), card)
                if charges == 1:
                    self.assertFalse(battle.activate_ability(unit.id))
                    self.assertEqual(battle.abilities.last_refusal, abilities.NO_CHARGES)

    def test_boss_bandit_two_charges_three_second_cooldown(self):
        battle, bandit = champion("BossBandit")
        self.assertTrue(battle.activate_ability(bandit.id))
        used = battle.time_ms
        run(battle, 59)  # +2950 ms
        self.assertEqual(battle.time_ms - used, 2950)
        self.assertFalse(battle.activate_ability(bandit.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.COOLDOWN)
        battle.step()  # +3000 ms
        self.assertTrue(battle.activate_ability(bandit.id))
        self.assertEqual(battle.sides[0].spent, 2 * E)
        run(battle, 80)
        self.assertFalse(battle.activate_ability(bandit.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.NO_CHARGES)


class RefusalTest(unittest.TestCase):
    def test_no_elixir_is_refused_with_nothing_changed(self):
        battle, monk = champion("Monk")
        set_elixir(battle, 0, 0)
        self.assertFalse(battle.activate_ability(monk.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.ELIXIR)
        self.assertNotEqual(monk.entity.state, S.CASTING)
        self.assertEqual(monk.ability_charges, 1)
        self.assertEqual(battle.sides[0].spent, 0)

    def test_a_deploying_champion_pays_and_casts_once_landed(self):
        # review-4 R4-4, was test_a_deploying_champion_is_refused. Real game:
        # the client's ability command (crforge AbilityCommand, traced on
        # client 16.635.1) has no deploy gate, and the button state
        # ChampionDeploying sits with Ready below ERR_START, i.e. it is not a
        # refusal. The press pays at once; the use is held pending (a second
        # press is refused PENDING) and the cast starts once the body lands.
        battle = AbilityBattle(decks=(("Monk",) * 8, ("Knight",) * 8))
        monk = spawned(battle, 0, "Monk", 9000, 10000, deploy_ms=None)
        battle.step()
        set_elixir(battle, 0, 10)
        self.assertEqual(monk.entity.state, S.DEPLOYING)
        self.assertTrue(battle.activate_ability(monk.id))
        cost = abilities.ability_of_row("Monk").mana_cost
        self.assertEqual(battle.sides[0].elixir, (10 - cost) * E)
        self.assertEqual(monk.ability_charges, 0)
        self.assertTrue(monk.ability_pending)
        self.assertFalse(battle.activate_ability(monk.id))
        self.assertIn(battle.abilities.last_refusal,
                      (abilities.PENDING, abilities.NO_CHARGES))
        battle.step()
        self.assertEqual(monk.entity.state, S.DEPLOYING)  # still held
        cast = None
        for step in range(30):  # DeployTime 1000
            battle.step()
            if monk.entity.state == S.CASTING:
                cast = step
                break
        self.assertIsNotNone(cast, "the held use never cast after the landing")
        self.assertFalse(monk.ability_pending)
        activated = [e for e in battle.abilities.log if e[3] == "activated"]
        self.assertEqual(len(activated), 1)

    def test_no_champion_battle_never_touches_the_deferred_pass(self):
        # Zero cost with no champion: the step returns before the deferred pass.
        battle = AbilityBattle(decks=(("Knight",) * 8, ("Knight",) * 8))
        calls = []
        battle.abilities._start_deferred_casts = lambda: calls.append(1)
        run(battle, 40)
        self.assertEqual(calls, [])

    def test_a_clone_never_gets_the_ability(self):
        battle, queen = champion("ArcherQueen")
        battle._clone_zone(0, 9000, 10000, {"radius": 3000}, 11, None)
        battle.step()
        clone = [u for u in battle.units if u.row == "ArcherQueen" and u.is_clone][0]
        self.assertFalse(battle.activate_ability(clone.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.CLONE)
        # The clone does not take the slot from the original.
        self.assertTrue(battle.activate_ability(queen.id))

    def test_a_dead_king_refuses(self):
        battle, queen = champion("ArcherQueen")
        king = battle.find_king(0)
        king.hp.hit_points = 0
        self.assertFalse(battle.activate_ability(queen.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.KING_GONE)

    def test_an_unknown_unit_falls_through_to_the_battle(self):
        battle, _ = champion("ArcherQueen")
        self.assertFalse(battle.activate_ability(123456))


class RegistryTest(unittest.TestCase):
    """register(row, effect, can_activate) plugs a hero in; an unregistered hero keeps the legacy path."""

    def setUp(self):
        self.saved = dict(abilities.EFFECTS)

    def tearDown(self):
        abilities.EFFECTS.clear()
        abilities.EFFECTS.update(self.saved)

    def hero(self):
        battle = AbilityBattle(decks=(("Knight",) * 8, ("Knight",) * 8), heroes={"Knight"})
        hero = spawned(battle, 0, "Knight", 9000, 10000)
        battle.step()
        set_elixir(battle, 0, 10)
        self.assertEqual(hero.row, "KnightHero")
        return battle, hero

    def test_an_unregistered_hero_keeps_todays_behaviour(self):
        # hero_abilities registers every hero row; unregister one to see the
        # legacy path (only a bare GoblinHero / TombstoneHero body, made without
        # its banner or passive monster, still reaches it).
        abilities.EFFECTS.pop("Knight_hero_Ability", None)
        battle, hero = self.hero()
        self.assertFalse(battle.abilities.handles(hero))
        self.assertTrue(battle.activate_ability(hero.id))
        # The legacy path charges no elixir.
        self.assertEqual(battle.sides[0].elixir, 10 * E)

    def test_a_registered_hero_pays_and_fires_at_its_trigger(self):
        fired = []
        name = abilities.register("KnightHero", lambda ctx: fired.append(ctx.battle.time_ms))
        self.assertEqual(name, "Knight_hero_Ability")
        battle, hero = self.hero()
        used = battle.time_ms
        self.assertTrue(battle.activate_ability(hero.id))
        self.assertEqual(battle.sides[0].elixir, 8 * E)
        run(battle, 5)
        self.assertEqual(fired, [used + 150])

    def test_no_target_refuses_before_paying(self):
        abilities.register("Knight_hero_Ability", lambda ctx: None,
                           can_activate=lambda battle, unit: False)
        battle, hero = self.hero()
        self.assertFalse(battle.activate_ability(hero.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.NO_TARGET)
        self.assertEqual(battle.sides[0].elixir, 10 * E)
        self.assertEqual(hero.ability_charges, 1)

    def test_a_row_without_an_ability_cannot_register(self):
        with self.assertRaises(KeyError):
            abilities.register("Knight", lambda ctx: None)


class FollowTest(unittest.TestCase):
    def test_the_ability_follows_the_newest_copy(self):
        battle, first = champion("ArcherQueen")
        self.assertTrue(battle.activate_ability(first.id))
        run(battle, 30)
        second = spawned(battle, 0, "ArcherQueen", 6000, 9000)
        battle.step()
        set_elixir(battle, 0, 10)
        # Charges refilled on the new copy; the old copy fights on without one.
        self.assertEqual(second.ability_charges, 1)
        self.assertFalse(battle.activate_ability(first.id))
        self.assertEqual(battle.abilities.last_refusal, abilities.NOT_FOLLOWED)
        self.assertTrue(battle.activate_ability(second.id))
        self.assertFalse(first.dead)

    def test_an_unused_old_copy_loses_the_slot_too(self):
        battle, first = champion("Monk")
        second = spawned(battle, 0, "Monk", 6000, 9000)
        battle.step()
        self.assertEqual(first.ability_charges, 0)
        self.assertFalse(battle.activate_ability(first.id))
        self.assertTrue(battle.activate_ability(second.id))

    def test_the_two_sides_have_their_own_slots(self):
        battle, mine = champion("Monk")
        theirs = spawned(battle, 1, "Monk", 9000, 22000)
        battle.step()
        set_elixir(battle, 1, 10)
        self.assertTrue(battle.activate_ability(mine.id))
        self.assertTrue(battle.activate_ability(theirs.id))


class RefundTest(unittest.TestCase):
    def test_golden_knight_killed_before_the_dash_gets_its_elixir_back(self):
        # RefundUntilDelivered: no target within 5000, so the ability waits.
        battle, knight = champion("GoldenKnight", y=6000)
        self.assertTrue(battle.activate_ability(knight.id))
        run(battle, 3)
        self.assertEqual(battle.sides[0].spent, 1 * E)
        set_elixir(battle, 0, 2)
        battle.on_death(knight)
        battle.step()
        self.assertEqual(battle.sides[0].elixir // E, 3)
        self.assertIn("refund_undelivered", [entry[3] for entry in battle.abilities.log])

    def test_golden_knight_after_the_dash_keeps_the_cost_spent(self):
        battle, knight = champion("GoldenKnight", y=10000)
        spawned(battle, 1, "Knight", 9000, 12000, wait_ms=100000)
        self.assertTrue(battle.activate_ability(knight.id))
        run(battle, 3)
        self.assertTrue(hasattr(knight, "gk_chain_started_ms"))
        battle.on_death(knight)
        battle.step()
        self.assertNotIn("refund_undelivered", [e[3] for e in battle.abilities.log])

    def test_skeleton_king_killed_inside_the_trigger_window_is_refunded(self):
        # No RefundWindow: the window is TriggerDelay 500, counted while casting.
        battle, king = champion("SkeletonKing")
        self.assertTrue(battle.activate_ability(king.id))
        run(battle, 4)  # 200 ms of the 500 ms window spent
        battle.on_death(king)
        battle.step()
        self.assertIn(("refund_window", 2),
                      [(e[3], e[4]) for e in battle.abilities.log])

    def test_skeleton_king_killed_after_the_trigger_is_not_refunded(self):
        battle, king = champion("SkeletonKing")
        self.assertTrue(battle.activate_ability(king.id))
        run(battle, 12)  # 600 ms: the window is spent
        battle.on_death(king)
        battle.step()
        self.assertNotIn("refund_window", [e[3] for e in battle.abilities.log])


class SchedulerTest(unittest.TestCase):
    def test_actions_run_in_time_then_queue_order(self):
        battle, unit = champion("Monk")
        system = battle.abilities
        order = []
        now = battle.time_ms
        system.schedule(now + 100, lambda: order.append("b"))
        system.schedule(now + 50, lambda: order.append("a"))
        system.schedule(now + 100, lambda: order.append("c"))
        run(battle, 3)
        self.assertEqual(order, ["a", "b", "c"])

    def test_an_owned_action_is_dropped_when_its_owner_dies(self):
        battle, unit = champion("Monk")
        system = battle.abilities
        order = []
        system.schedule(battle.time_ms + 100, lambda: order.append("owned"), owner=unit)
        system.schedule(battle.time_ms + 100, lambda: order.append("kept"), owner=unit,
                        keep_after_death=True)
        battle.on_death(unit)
        run(battle, 4)
        self.assertEqual(order, ["kept"])


class ForkTest(unittest.TestCase):
    """Bridge.fork deep-copies the battle: a queued ability action must act on
    the fork's bodies, not the source's (AbilitySystem.__deepcopy__)."""

    def test_a_fork_runs_its_own_queued_summons(self):
        import copy
        battle = AbilityBattle(decks=(("SkeletonKing",) * 8, ("Knight",) * 8))
        king = spawned(battle, 0, "SkeletonKing", 9000, 10000)
        run(battle, 30)
        set_elixir(battle, 0, 10)
        self.assertTrue(battle.activate_ability(king.id))
        fork = copy.deepcopy(battle)

        def skeletons(b):
            return len([u for u in b.units if u.row == "SkeletonKingSkeleton"])

        run(fork, 60)
        self.assertEqual(skeletons(fork), 6)   # 6 with no souls
        self.assertEqual(skeletons(battle), 0)  # the source has not stepped
        run(battle, 60)
        self.assertEqual(skeletons(battle), 6)


class DeckRuleTest(unittest.TestCase):
    def test_one_champion_per_deck(self):
        deck = ["Knight", "ArcherQueen", "GoldenKnight", "Fireball", "Zap", "Hog Rider",
                "Musketeer", "Cannon"]
        problems = abilities.deck_violations(deck)
        self.assertTrue(any("more than one champion" in p for p in problems))
        deck[2] = "Valkyrie"
        self.assertEqual(abilities.deck_violations(deck), [])

    def test_goblinstein_is_a_champion_card(self):
        self.assertEqual(abilities.champion_row_of_card("Goblinstein"), "goblinstein_doctor")
        self.assertIsNone(abilities.champion_row_of_card("Knight"))

    def test_at_most_two_hero_or_champion_cards(self):
        deck = ["Knight", "Valkyrie", "Monk", "Fireball", "Zap", "Hog Rider", "Musketeer",
                "Cannon"]
        self.assertEqual(abilities.deck_violations(deck, heroes={"Knight"}), [])
        problems = abilities.deck_violations(deck, heroes={"Knight", "Valkyrie"})
        self.assertTrue(any("more than two" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
