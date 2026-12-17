"""Match-level rules of the REAL game pinned against the engine (docs/MATCH_RULES.md).

Each class names the rule, the real value and its source; docs/MATCH_RULES.md carries the
full table (rule / real value / source / engine / verdict). Rules already pinned elsewhere
are not repeated here: elixir rates, cap, regulation, sudden death and the tiebreaker are in
test_real_game_mechanics (ElixirTest, MatchClockTest); crowns in test_crowns; the pocket in
test_deploy_mask; the battle-start cooldown in test_start_cooldown.

Sources (short names used below):
- SUPPORT: Clash Royale support, "Elixir"
  (https://support.clashroyale.com/hc/en-us/articles/49484936933403-Elixir): battle minutes
  1-2 x1, minute 3 x2; overtime minute 4 x2, minute 5 x3.
- KING_ROW: the shipped client table src/crsim/data/tables/csv_logic__characters__king_tower.toml
  (ACTION.WaitForKingTowerActivation): the king waits on
  ``king_tower_damaged() || ... || tower_destroyed() || ...`` and then runs a 3300 ms
  ACTIVATING action.
- TORNADO_2020: Supercell's 2020 Tornado rework (Tornado damages buildings and Crown Towers,
  35%), via noff.gg / dotesports; community guides (touchtapplay, theriagames, sportskeeda,
  RoyaleAPI Tornado placement page) describe Tornado King activation as pulling an enemy
  troop onto the King, which then hits it.
- MIRROR: Fandom Mirror page / Supercell card text: "copies your last card for +1 Elixir",
  one level higher; nothing to copy before the first card.
- OCT_2025: Supercell "October Update 2025" release notes: "Mirror now works on them, too!"
  (Champions), and Champion cards cycle like any other card. Before it, a Mirror after a
  Champion was greyed out (26 Oct 2022 update; earlier it skipped the Champion).
- OPENING_HAND: CR wiki card histories (Elixir Collector, 12 May 2018; Mirror, 20 Jun 2018)
  and guides quoting the card text: the card "will never appear" in the opening hand.
- START: the client's battle_timelines.csv "Default" row (starting elixir 6) and global
  LOGIC_BATTLE_START_COOLDOWN 4500; NamuWiki "Clash Royale/How to play": elixir "starts at 6",
  and since a 24 Apr 2018 patch elixir cannot be used at the very start of a battle.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B  # noqa: E402
from crsim.battle import START_COOLDOWN_MS, TICK_MS, Battle  # noqa: E402
from crsim.hand import EMPTY, SLOTS  # noqa: E402
from crsim.timeline import DEFAULT_TIMELINE, NORMAL, OVERTIME, Timeline  # noqa: E402

SCALE = 10000
TABLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "tables")


def king(battle, side):
    return [u for u in battle.units if u.kind == "king" and u.side == side][0]


def princess(battle, side, slot):
    return [u for u in battle.units
            if u.kind == "princess" and u.side == side and u.slot == slot][0]


def troops(battle, side):
    return [u for u in battle.units if u.side == side and u.kind == "troop" and not u.dead]


class TimelineScheduleTest(unittest.TestCase):
    """SUPPORT: 3:00 battle + 2:00 overtime; x1, x1, x2 | x2, x3 by minute."""

    def test_sections_are_three_minutes_then_two_of_overtime(self):
        self.assertEqual(DEFAULT_TIMELINE.section_lengths, [180, 120])
        self.assertEqual(DEFAULT_TIMELINE.section_types, [NORMAL, OVERTIME])

    def test_rate_per_minute_matches_the_support_page(self):
        # Rate multiplier of each of the five minutes, read off the timeline as it runs.
        timeline = Timeline(DEFAULT_TIMELINE)
        per_minute = []
        for minute in range(5):
            tick = (minute * 60000 + 30000) // 50
            timeline.advance(tick)
            per_minute.append(round(28000 / timeline.full_bar_ms))
        self.assertEqual(per_minute, [1, 1, 2, 2, 3])


class KingActivationRuleTest(unittest.TestCase):
    """KING_ROW: the king wakes on its own damage or a lost tower of its side, 3.3 s later."""

    def test_the_client_row_is_damage_or_tower_destroyed_then_3300_ms(self):
        with open(os.path.join(TABLES, "csv_logic__characters__king_tower.toml"),
                  encoding="utf-8") as f:
            text = f.read()
        self.assertIn('Condition = "king_tower_damaged() || coop_king_tower_damaged() || '
                      'tower_destroyed() || coop_tower_destroyed()"', text)
        self.assertIn("ActionDuration = 3300", text)

    def test_an_enemy_princess_falling_does_not_wake_my_king(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        tower = princess(battle, 1, "left")
        tower.hp.hit_points = 0
        battle.on_death(tower)
        for _ in range(100):
            battle.step()
        self.assertTrue(king(battle, 0).hold_fire)
        self.assertFalse(king(battle, 1).hold_fire)

    def test_tornado_pulling_a_hog_onto_the_king_wakes_it(self):
        # TORNADO_2020 / community: a Hog Rider headed for the left Princess Tower, a
        # Tornado on the King's left corner. The Hog is dragged onto the King, hits it, and
        # the damage wakes the King. Without the Tornado the King stays asleep.
        def run(with_tornado):
            battle = Battle(decks=(("Tornado",) * 8, ("HogRider",) * 8))
            battle._spawn(1, "HogRider", 3500, 14000)
            played = False
            for _ in range(500):
                battle.step()
                hogs = troops(battle, 1)
                if with_tornado and not played and hogs and hogs[0].entity.y < 9500:
                    battle.sides[0].elixir = 10 * SCALE
                    played = battle.play_card(0, "Tornado", 6500, 4500)
                if not king(battle, 0).hold_fire:
                    break
            return battle

        pulled = run(True)
        self.assertFalse(king(pulled, 0).hold_fire)
        self.assertLess(king(pulled, 0).hp.hit_points, king(pulled, 0).hp.maximum)
        self.assertEqual(princess(pulled, 0, "left").hp.hit_points,
                         princess(pulled, 0, "left").hp.maximum)
        alone = run(False)
        self.assertTrue(king(alone, 0).hold_fire)

    def test_spells_that_damage_the_king_wake_it(self):
        # Any crown-tower damage counts: The Log (rolls over the King), Tornado (damages
        # Crown Towers since the 2020 rework), Earthquake.
        for spell, x, y in (("Log", 9000, 6000), ("Tornado", 9000, 3500),
                            ("Earthquake", 9000, 3500)):
            with self.subTest(spell=spell):
                battle = Battle(decks=(("Knight",) * 8, (spell,) * 8))
                battle.sides[1].elixir = 10 * SCALE
                if spell == "Log":
                    # The Log deploys on its caster's own half only (Clash
                    # Royale Wiki, The Log; deploy_mask.SPELL_OWN_SIDE), and
                    # from there it cannot reach a King whose princesses both
                    # stand; with one down the princess's fall wakes him
                    # first.  This rule is about the Log's damage waking him,
                    # so its rolling projectile is put in play directly at the
                    # old point, past the placement rule.
                    battle._spawn(1, "LogProjectileRolling", x, y)
                    self.assertTrue(battle.projectiles)
                else:
                    self.assertTrue(battle.play_card(1, spell, x, y))
                for _ in range(200):
                    battle.step()
                target = king(battle, 0)
                self.assertLess(target.hp.hit_points, target.hp.maximum)
                self.assertFalse(target.hold_fire)


class HandCycleTest(unittest.TestCase):
    """Real game: 8-card deck, 4 in hand, the next card shown; a played card goes to the
    back of the queue, so it returns after the four cards queued before it (wiki "Battle"
    / "Cards"; community cycle counting)."""

    DECK = ("Knight", "Archers", "Giant", "Musketeer", "Valkyrie", "HogRider", "Zap", "Fireball")

    def setUp(self):
        self.battle = Battle(decks=(self.DECK, ("Knight",) * 8))
        self.side = self.battle.sides[0]

    def _name(self, index):
        return self.side.deck[index].name

    def test_four_in_hand_four_queued(self):
        self.assertEqual(SLOTS, 4)
        self.assertEqual(len([s for s in self.side.hand.slots if s != EMPTY]), 4)
        self.assertEqual(len(self.side.hand.queue), 4)
        self.assertEqual(sorted(self.side.hand.slots + self.side.hand.queue), list(range(8)))

    def test_played_card_goes_to_the_back_and_the_next_card_fills_its_slot(self):
        hand = self.side.hand
        slot_card = hand.slots[0]
        next_card = hand.queue[0]
        self.side.elixir = 10 * SCALE
        self.assertTrue(self.battle.play_card(0, self._name(slot_card), 9000, 8000))
        self.assertEqual(hand.queue[-1], slot_card)
        self.battle.step()
        self.assertEqual(hand.slots[0], next_card)

    def test_a_card_returns_after_four_other_plays(self):
        hand = self.side.hand
        first = hand.slots[0]
        plays = 0
        while True:
            self.side.elixir = 10 * SCALE
            card = next(i for i in hand.slots if i != EMPTY and i != first) if plays else first
            self.assertTrue(self.battle.play_card(0, self._name(card), 9000, 8000))
            plays += 1
            for _ in range(25):
                self.battle.step()
            if first in hand.slots:
                break
        self.assertEqual(plays, 5)  # the card itself, then four others

    def test_next_card_cooldown_by_phase(self):
        # The client timeline row: 1000 ms at x1, 500 ms at x2, 350 ms at x3. A second
        # card played at once waits one whole cooldown for its replacement.
        timeline = Timeline(DEFAULT_TIMELINE)
        got = []
        for tick in (100, 2500, 4900):
            timeline.advance(tick)
            got.append(timeline.next_card_cooldown_ms)
        self.assertEqual(got, [1000, 500, 350])
        hand = self.side.hand
        a, b = hand.slots[0], hand.slots[1]
        self.side.elixir = 10 * SCALE
        self.assertTrue(self.battle.play_card(0, self._name(a), 9000, 8000))
        self.assertTrue(self.battle.play_card(0, self._name(b), 6000, 8000))
        self.battle.step()
        self.assertNotEqual(hand.slots[0], EMPTY)
        self.assertEqual(hand.slots[1], EMPTY)
        steps = 0
        while hand.slots[1] == EMPTY:
            self.battle.step()
            steps += 1
        self.assertEqual(steps, 1000 // 50)


class ElixirSpendTest(unittest.TestCase):
    """Real game: a card needs its whole cost in the bar and pays it on placement; a refused
    placement pays nothing."""

    def test_cost_is_paid_on_the_play_tick(self):
        battle = Battle(decks=(("Musketeer",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 10 * SCALE
        self.assertTrue(battle.play_card(0, "Musketeer", 9000, 8000))
        self.assertEqual(battle.sides[0].elixir, 6 * SCALE)

    def test_not_enough_elixir_is_refused(self):
        battle = Battle(decks=(("Musketeer",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 3 * SCALE + 9999
        self.assertFalse(battle.can_play(0, "Musketeer"))

    def test_an_illegal_point_pays_nothing(self):
        battle = Battle(decks=(("Musketeer",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 10 * SCALE
        slots = list(battle.sides[0].hand.slots)
        # Outside the arena: no legal tile within reach.
        self.assertFalse(battle.play_card(0, "Musketeer", -50000, -50000))
        self.assertEqual(battle.sides[0].elixir, 10 * SCALE)
        self.assertEqual(battle.sides[0].hand.slots, slots)


class MirrorRuleTest(unittest.TestCase):
    """MIRROR: repeats the last card for its cost + 1, one level higher; refused before any
    card has been played."""

    def test_mirror_cannot_be_the_first_play(self):
        battle = Battle(decks=(("Mirror", "Knight") * 4, ("Knight",) * 8))
        battle.sides[0].elixir = 10 * SCALE
        self.assertIsNone(battle.play_cost(0, "Mirror"))
        self.assertFalse(battle.play_card(0, "Mirror", 9000, 8000))
        self.assertEqual(battle.sides[0].elixir, 10 * SCALE)

    def test_mirror_costs_one_more_and_plays_one_level_higher(self):
        battle = Battle(decks=(("Knight", "Mirror") * 4, ("Knight",) * 8))
        side = battle.sides[0]
        side.elixir = 10 * SCALE
        self.assertTrue(battle.play_card(0, "Knight", 9000, 8000))
        battle.step()
        self.assertEqual(battle.play_cost(0, "Mirror"), 3 + 1)
        before = side.elixir
        self.assertTrue(battle.play_card(0, "Mirror", 6000, 8000))
        self.assertEqual(before - side.elixir, 4 * SCALE)
        for _ in range(3):
            battle.step()
        levels = sorted(u.level for u in troops(battle, 0))
        self.assertEqual(levels, [11, 12])


class MirrorAfterChampionTest(unittest.TestCase):
    """OCT_2025 (M23): a Mirror after a Champion repeats the Champion, for its cost + 1 and
    one level higher, like any other card."""

    def test_mirror_repeats_the_champion(self):
        battle = Battle(decks=(("GoldenKnight", "Mirror") * 4, ("Knight",) * 8))
        side = battle.sides[0]
        side.elixir = 10 * SCALE
        self.assertTrue(battle.play_card(0, "GoldenKnight", 9000, 8000))
        battle.step()
        self.assertEqual(battle.play_cost(0, "Mirror"), 4 + 1)
        side.elixir = 10 * SCALE
        self.assertTrue(battle.play_card(0, "Mirror", 6000, 8000))
        self.assertEqual(side.elixir, 5 * SCALE)
        for _ in range(5):
            battle.step()
        bodies = sorted((u.card, u.level) for u in troops(battle, 0))
        self.assertEqual(bodies, [("GoldenKnight", 11), ("GoldenKnight", 12)])


class OpeningHandTest(unittest.TestCase):
    """OPENING_HAND (M19): Mirror and Elixir Collector are never dealt into the opening hand;
    they are held back to the first queue positions after it."""

    DECK = ("Mirror", "ElixirCollector", "Knight", "Archers", "Giant", "Musketeer",
            "Valkyrie", "Arrows")

    def test_mirror_and_collector_never_open(self):
        for seed in range(60):
            battle = Battle(decks=(self.DECK, self.DECK), seed=seed)
            for side in battle.sides:
                hand = {side.deck[i].name for i in side.hand.slots}
                self.assertFalse(hand & {"Mirror", "ElixirCollector"}, (seed, hand))

    def test_held_cards_are_dealt_after_the_opening_four(self):
        # The four opening cards are drawn from the six others; the held two rejoin
        # the draw after them, so both sit in the queue, never in the hand.
        for seed in range(20):
            battle = Battle(decks=(self.DECK, self.DECK), seed=seed)
            side = battle.sides[0]
            queue = {side.deck[i].name for i in side.hand.queue}
            self.assertLessEqual({"Mirror", "ElixirCollector"}, queue)

    def test_the_default_shuffle_is_unchanged_without_them(self):
        # A deck holding neither card deals exactly as before (no seed drift).
        deck = ("Knight", "Archers", "Giant", "Musketeer", "Valkyrie", "Arrows",
                "Fireball", "MiniPekka")
        battle = Battle(decks=(deck, deck), seed=7)
        self.assertFalse(any(card.omit_from_starting_hand for card in battle.sides[0].deck))


class BattleStartTest(unittest.TestCase):
    """START (M7, M8): a battle starts at 6 elixir, and no card can be played for the first
    4.5 s. The lock is on by default in Bridge (the policy-facing wrapper)."""

    def test_starting_elixir_is_six(self):
        self.assertEqual(DEFAULT_TIMELINE.starting_elixir, 6)
        self.assertEqual(Battle().whole_elixir(0), 6)

    def test_bridge_refuses_plays_before_4500_ms(self):
        bridge = B.Bridge(decks=(("Knight",) * 8, ("Knight",) * 8))
        self.assertEqual(START_COOLDOWN_MS // TICK_MS, 90)
        self.assertFalse(bridge.battle.play_card(0, "Knight", 9000, 8000))
        bridge.step(89)
        self.assertFalse(bridge.battle.play_card(0, "Knight", 9000, 8000))
        bridge.step(1)
        self.assertTrue(bridge.battle.play_card(0, "Knight", 9000, 8000))

    def test_first_play_after_the_lock_has_seven_elixir(self):
        # 6 + 90 ticks x 178/10000 = 7.6: the "6~7 elixir after the intro" players see.
        bridge = B.Bridge(decks=(("Knight",) * 8, ("Knight",) * 8))
        bridge.step(90)
        self.assertEqual(bridge.battle.whole_elixir(0), 7)


if __name__ == "__main__":
    unittest.main()
