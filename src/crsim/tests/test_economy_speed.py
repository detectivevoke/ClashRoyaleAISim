"""Pins the economy and movement-speed claims in the development notes.

Items covered:

* 3.4 movement speed units and the five tiers (30/45/60/90/120 game units per
  50 ms tick; the "tiles per minute" reading is refuted, see docs/SPEED_UNIT.md)
* 3.5 elixir regeneration rate (real: 2.80 s per elixir)
* 3.6 elixir phases (1x -> 2x -> 3x), their boundaries and per-full-bar rates
* 3.12 hand / slot cooldown (FIFO, next-card preview, lock duration)

None of these tests changes engine behaviour.  They pin what crsim does today and
record where it diverges from the reference, so a future fix has a failing test
waiting for it.
"""

import copy
import inspect
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, MAX_MANA, TICK_MS
from crsim.battle_state import BattleState, REVERSE_ALIASES
from crsim.card_data_all import CARDS
from crsim.hand import Hand
from crsim.timeline import DEFAULT_TIMELINE, Timeline
from crsim.tilemap import CELL_UNITS

# The five real movement tiers, in game units per 50 ms tick (docs/SPEED_UNIT.md).
SPEED_TIERS = {30, 45, 60, 90, 120}

# One tile is two 500-unit routing cells, so a tile is 1000 game units.
UNITS_PER_TILE = 2 * CELL_UNITS

# The refuted "tiles per minute" reading would scale the raw field by
# 1000 units/tile / 60 s/min / 20 ticks/s = 5/6 per tick.  Kept only so the
# tests can show the recordings and the community timings reject it.
RAW_UNITS_PER_TICK_FACTOR = UNITS_PER_TILE / 60.0 / 20.0

REPLAYS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "replays")


def _battle_at_phase(tick):
    """A battle whose timeline has been advanced to ``tick`` without simulating it."""
    battle = Battle()
    battle.sides[0].elixir = 100000
    if tick:
        battle.tick = tick
        battle.time_ms = tick * TICK_MS
        battle.step()
    return battle


class CardSpeedTierTest(unittest.TestCase):
    """3.4: every character/building row's raw speed against the five-tier table."""

    def test_card_speed_rows_are_on_the_five_tiers(self):
        counts = {}
        for row in CARDS.values():
            speed = row.get("speed", 0) or 0
            counts[speed] = counts.get(speed, 0) + 1

        # The current shipped data, pinned.  If this changes, re-run the audit.
        self.assertEqual(
            counts, {0: 103, 30: 1, 40: 3, 45: 17, 60: 93, 90: 31, 120: 29},
            "distinct raw `speed` histogram changed:\n%s" % (
                "\n".join("  %s: %d" % item for item in sorted(counts.items())),))
        self.assertEqual(len(CARDS), 277)

        off_tier = {name: (row.get("speed", 0) or 0)
                    for name, row in CARDS.items()
                    if (row.get("speed", 0) or 0) not in SPEED_TIERS
                    and (row.get("speed", 0) or 0) != 0}
        detail = "\n".join("  %s: %s" % item for item in sorted(off_tier.items()))
        # 3 nonzero rows carry 40, which is not one of 30/45/60/90/120.
        self.assertEqual(
            off_tier,
            {"EliteArcherHero_Dummy": 40,
             "IceWizardHero_IceCube": 40,
             "PhoenixEgg": 40},
            "off-tier raw `speed` rows (%d):\n%s" % (len(off_tier), detail))
        self.assertEqual(set(counts) - SPEED_TIERS - {0}, {40},
                         "off-tier speed values: %s" % detail)

    def test_movement_speed_is_consumed_as_game_units_per_tick(self):
        """A raw speed of 60 is spent as 60 game units per 50 ms, i.e. 1.2 tiles/s.

        This is the real game's convention (docs/SPEED_UNIT.md, RealGameSpeedScaleTest):
        the game's own traces move a speed-60 unit 60 units a frame.  The
        "60 tiles/minute = 1.0 tile/s" reading this test used to record as the
        reference is unsourced and refuted; its numbers are kept below only to
        show it differs from what the engine (correctly) does.
        """
        self.assertEqual(CELL_UNITS, 500)
        self.assertEqual(UNITS_PER_TILE, 1000)

        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "Knight", 9000, 10000))
        battle.step()
        knight = [unit for unit in battle.units if unit.card == "Knight"][0]
        raw = CARDS["Knight"]["speed"]
        self.assertEqual(raw, 60)
        self.assertEqual(knight.speed_config.speed, raw)
        # Deploying units spend no budget; let the 1 s deploy finish first.
        for _ in range(21):
            battle.step()
        self.assertEqual(knight.movement_queries.speed_budget(), raw)

        # The displacement one moving tick actually spends is the budget (60).
        start = (knight.entity.x, knight.entity.y)
        for _ in range(10):
            battle.step()
        end = (knight.entity.x, knight.entity.y)
        distance = ((end[0] - start[0]) ** 2 + (end[1] - start[1]) ** 2) ** 0.5
        self.assertAlmostEqual(distance / 10.0, 60.0, delta=1.0)

        engine_tiles_per_second = raw * 20 / float(UNITS_PER_TILE)
        refuted_tiles_per_minute_reading = raw / 60.0
        self.assertAlmostEqual(engine_tiles_per_second, 1.2)
        self.assertAlmostEqual(refuted_tiles_per_minute_reading, 1.0)
        # The refuted reading would spend 50 units a tick, not the 60 the game does.
        self.assertAlmostEqual(raw * RAW_UNITS_PER_TICK_FACTOR, 50.0)
        self.assertNotEqual(raw * RAW_UNITS_PER_TICK_FACTOR, raw)


def _load_recording(name):
    import gzip
    import json
    with gzip.open(os.path.join(REPLAYS, name + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
        return [json.loads(line) for line in stream]


def _modal_steps(frames):
    """For each row, the most common nonzero per-frame displacement (rounded units)."""
    import collections
    steps = collections.defaultdict(collections.Counter)
    previous = {}
    for frame in frames:
        current = {}
        for entity in frame["entities"]:
            current[entity["id"]] = entity
            before = previous.get(entity["id"])
            if before is None or before.get("row") != entity.get("row") or not entity.get("row"):
                continue
            step = round(((entity["x"] - before["x"]) ** 2 + (entity["y"] - before["y"]) ** 2) ** 0.5)
            if step:
                steps[entity["row"]][step] += 1
        previous = current
    return {row: counter.most_common(1)[0][0] for row, counter in steps.items()}


class RealGameSpeedScaleTest(unittest.TestCase):
    """docs/SPEED_UNIT.md: the speed column is game units per 50 ms frame in the real game.

    Two independent real-game sources settle it:

    * the game's own tick traces (crforge's recorded battles, checked in under
      data/replays): every walking row moves its speed column per frame, the
      frame is 50 ms (double elixir starts on frame 2401 = 120 s, the documented
      "last minute"; 178/10000 elixir a frame = 2.81 s per elixir), and a tile is
      1000 units (the princess towers sit at x 3500 and 14500 of the 18-tile-wide arena);
    * 2016 community stopwatch timings (Fandom discussion "Troop speed in relation
      to arena size", 2016-08-13, training camp, deployed in front of one's own
      tower, walking to the enemy tower): Knight reached it at ~12 s and swung in
      the 13th second, Giant ~16 s / 17th, Mini P.E.K.K.A ~8 s / 9th, Hog Rider
      ~6 s / 7th.  The engine's first tower damage lands inside those windows; the
      tiles-per-minute reading (walking 1/1.2 as fast) lands 1.5-2.5 s late.
    """

    def test_recorded_game_traces_move_the_speed_column_per_frame(self):
        knight = _load_recording("knight")
        real_ladder = _load_recording("real_ladder")
        scripted = _load_recording("scripted_ladder")

        # Frame length: 178 milli-elixir units a frame and the 2x phase on frame 2401.
        self.assertEqual(scripted[1]["sides"][0]["elixir"] - scripted[0]["sides"][0]["elixir"], 178)
        doubled = next(i for i in range(1, len(scripted))
                       if scripted[i]["sides"][0]["elixir"] - scripted[i - 1]["sides"][0]["elixir"] == 357)
        self.assertEqual(doubled, 2401)  # 120 s of 50 ms frames, then the last minute
        self.assertAlmostEqual(10000.0 / 178 * 0.050, 2.81, places=2)

        # Tile size: the 18-tile-wide arena's princess towers at 3500 / 14500.
        towers = sorted(e["x"] for e in knight[0]["entities"]
                        if e.get("row") == "PrincessTower" and e["side"] == 0)
        self.assertEqual(towers, [3500, 14500])
        self.assertEqual(towers[0] + towers[1], 18 * UNITS_PER_TILE)

        modal = {}
        for frames in (knight, real_ladder, scripted):
            modal.update(_modal_steps(frames))
        walkers = ("Knight", "Barbarian", "Phoenix", "MegaKnight", "LavaPups",  # 60
                   "Skeleton", "Minion", "SkeletonWarrior", "Assassin",         # 90
                   "Goblin_Stab", "SpearGoblin",                                # 120
                   "LavaHound", "ElectroGiant")                                 # 45
        for row in walkers:
            speed = CARDS[row]["speed"]
            self.assertLessEqual(abs(modal[row] - speed), 1,
                                 "%s: recorded %d units/frame, speed column %d"
                                 % (row, modal[row], speed))
            # The tiles-per-minute reading (speed * 5/6) is rejected by every row.
            self.assertGreater(abs(modal[row] - speed * RAW_UNITS_PER_TICK_FACTOR), 6, row)

    def test_engine_walk_to_the_enemy_tower_matches_community_timings(self):
        # (card, community "reached" second, community "swung on the Nth second")
        timings = (("Knight", 12, 13), ("Giant", 16, 17), ("MiniPekka", 8, 9), ("HogRider", 6, 7))
        for card, reached, swung in timings:
            battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
            battle.sides[0].elixir = 100000
            # "In front of the tower": one tile ahead of the left princess tower's front.
            self.assertTrue(battle.play_card(0, card, 3500, 9500))
            start = battle.tick
            battle.step()  # the play materialises on the next step
            unit = [u for u in battle.units if u.card == card][0]
            tower = [u for u in battle.units
                     if u.side == 1 and u.kind != "king" and u.entity.x == 3500][0]
            full = tower.hp.hit_points
            last_pos, last_move = None, start
            for _ in range(30 * 20):
                battle.step()
                pos = (unit.entity.x, unit.entity.y)
                if pos != last_pos:
                    last_move = battle.tick
                last_pos = pos
                if tower.hp.hit_points < full:
                    break
            seconds = (battle.tick - start) / 20.0
            walking = (last_move - start) / 20.0 - 1.0  # the 1 s deploy is not walking
            # Engine first damage lands in the community window: reached .. end of the swing second.
            self.assertGreaterEqual(seconds, reached, card)
            self.assertLessEqual(seconds, swung + 0.5, "%s: %.2f s" % (card, seconds))
            # Walking 1/1.2 as fast (tiles per minute) would land outside it.
            self.assertGreater(seconds + walking * 0.2, swung + 0.5,
                               "%s: %.2f s, walking %.2f s" % (card, seconds, walking))


class ElixirRateTest(unittest.TestCase):
    """3.5: measured regeneration against the real 2.80 s per elixir."""

    def test_elixir_regeneration_is_2_808_seconds_per_elixir(self):
        battle = Battle()
        start = battle.sides[0].elixir
        for _ in range(20):  # one second at 20 ticks/s
            battle.step()
        gained = battle.sides[0].elixir - start

        # MAX_MANA * 500000 // full_bar_ms = 10 * 500000 // 28000 = 178.
        self.assertEqual(MAX_MANA, 10)
        self.assertEqual(DEFAULT_TIMELINE.full_bar_ms[0], 28000)
        self.assertEqual(gained, 3560)
        self.assertEqual(gained // 20, 178)

        seconds_per_elixir = 10000.0 / gained
        self.assertAlmostEqual(seconds_per_elixir, 2.808988764, places=6)
        self.assertAlmostEqual(seconds_per_elixir, 2.80, delta=0.02)
        self.assertAlmostEqual(seconds_per_elixir * 10, 28.08988764, places=6)
        # The timeline says 28.0 s for a full bar; integer truncation adds ~0.09 s.
        self.assertAlmostEqual(DEFAULT_TIMELINE.full_bar_ms[0] / 1000.0, 28.0)


class ElixirPhaseTest(unittest.TestCase):
    """3.6: phase boundaries and per-phase rates."""

    def test_timeline_declares_120_120_60_second_rates(self):
        self.assertEqual(DEFAULT_TIMELINE.rate_lengths, [120, 120, 60])
        self.assertEqual(DEFAULT_TIMELINE.full_bar_ms, [28000, 14000, 9300])
        self.assertEqual(DEFAULT_TIMELINE.section_lengths, [180, 120])
        self.assertEqual(DEFAULT_TIMELINE.cooldown_lengths, [120, 120, 60])
        self.assertEqual(DEFAULT_TIMELINE.cooldown_ms, [1000, 500, 350])

    def test_phase_boundaries_are_120s_and_240s(self):
        battle = Battle()
        # Jump to one tick before each boundary and let the Battle step across it.
        for boundary_tick, next_rate in ((2400, 1), (4800, 2)):
            battle.tick = boundary_tick - 1
            battle.time_ms = (boundary_tick - 1) * TICK_MS
            battle.step()  # advance the timeline to the tick before the boundary
            self.assertEqual(battle.timeline.rate, next_rate - 1)
            battle.step()  # cross the boundary
            self.assertEqual(battle.tick - 1, boundary_tick)
            self.assertEqual(battle.timeline.rate, next_rate)

        # (a) phase 1 is 0..120 s; (b) phase 2 is 120..240 s; (c) phase 3 after.
        self.assertEqual(2400 * TICK_MS / 1000.0, 120.0)
        self.assertEqual(4800 * TICK_MS / 1000.0, 240.0)

    def test_phase_three_starts_at_240s_although_the_reference_says_180s(self):
        """Divergence: DEFAULT_TIMELINE gives 3x at 4:00, not at the 3:00 overtime start.

        The row's rate_lengths are [120, 120, 60]: 1x for 120 s, 2x for the next
        120 s (through 4:00), then 3x for the last 60 s.  The reference (§3.6) says
        1x -> 2x at 2:00 -> 3x at 3:00 with overtime at 3x, i.e. 3x should start at
        the 180 s section boundary.  This pins today's behaviour; a fix belongs in
        the timeline row (or in how the row is read), not in this test.
        """
        battle = _battle_at_phase(3600)  # 3:00, the reference's overtime start
        self.assertEqual(battle.timeline.rate, 1)
        self.assertTrue(battle.timeline.overtime())
        self.assertNotEqual(battle.timeline.rate, 2)
        self.assertEqual(_battle_at_phase(4800).timeline.rate, 2)

    def test_full_bar_fill_times_are_28_14_and_9_3_seconds(self):
        # (d) 28/14/9.3 s per full bar (10 elixir), measured by stepping a battle.
        expected = {0: (28000, 28.1), 1: (14000, 14.05), 2: (9300, 9.35)}
        for phase, (full_bar_ms, expected_seconds) in expected.items():
            battle = _battle_at_phase(2400 * phase)
            self.assertEqual(battle.timeline.rate, phase)
            self.assertEqual(battle.timeline.full_bar_ms, full_bar_ms)
            battle.sides[0].elixir = 0
            battle.sides[1].elixir = 0
            ticks = 0
            while battle.sides[0].elixir < 100000 and ticks < 1000:
                battle.step()
                ticks += 1
            measured = ticks * TICK_MS / 1000.0
            self.assertAlmostEqual(measured, expected_seconds, places=2)
            self.assertAlmostEqual(measured, full_bar_ms / 1000.0, delta=0.15)

    def test_phase_lengths_are_data_driven_but_battle_hardcodes_the_default_row(self):
        # Battle does not take a timeline row; it hardcodes DEFAULT_TIMELINE.
        self.assertNotIn("timeline", inspect.signature(Battle.__init__).parameters)
        self.assertIs(Battle().timeline.row, DEFAULT_TIMELINE)

        # A custom row is honoured by Timeline, so the phases are configurable by
        # replacing battle.timeline (or, better, by adding a constructor argument).
        row = copy.copy(DEFAULT_TIMELINE)
        row.rate_lengths = [60, 60, 60]
        row.full_bar_ms = [56000, 28000, 14000]
        custom = Timeline(row)
        custom.advance(1200)  # 60 s
        self.assertEqual(custom.rate, 1)
        custom = Timeline(row)
        custom.advance(2400)  # 120 s
        self.assertEqual(custom.rate, 2)

        # The default row still switches at 120 s and 240 s.
        default = Timeline(DEFAULT_TIMELINE)
        default.advance(2399)
        self.assertEqual(default.rate, 0)
        default.advance(2400)
        self.assertEqual(default.rate, 1)


class HandCooldownTest(unittest.TestCase):
    """3.12: FIFO cycle, next-card preview and the slot lock."""

    def test_played_card_goes_to_the_back_and_queue_front_is_the_preview(self):
        hand = Hand()
        hand.deal(list(range(8)))
        self.assertEqual(hand.slots, [0, 1, 2, 3])
        self.assertEqual(hand.queue, [4, 5, 6, 7])
        preview = hand.queue[0]
        self.assertEqual(preview, 4)

        played = hand.remove_from_hand(1)
        self.assertEqual(played, 1)
        self.assertEqual(hand.slots, [0, -1, 2, 3])
        self.assertEqual(hand.queue, [4, 5, 6, 7, 1])

        # With an idle cooldown the queue front fills the first empty slot...
        self.assertEqual(hand.refill(1000), 1)
        self.assertEqual(hand.slots, [0, 4, 2, 3])
        self.assertEqual(hand.queue, [5, 6, 7, 1])
        # ...so the preview is now the next card, and the played card is at the back.
        self.assertEqual(hand.queue[0], 5)
        self.assertEqual(hand.queue[-1], 1)

        # After the lock, the next queue front enters and the order is still FIFO.
        for _ in range(20):
            hand.refill(1000)
        hand.remove_from_hand(2)
        for _ in range(21):
            hand.refill(1000)
        self.assertEqual(hand.slots[1], 4)
        self.assertEqual(hand.queue[0], 6)

    def test_engine_next_card_preview_is_the_queue_front_card(self):
        battle = Battle()
        hand = battle.sides[0].hand
        preview_index = hand.queue[0]
        preview_name = battle.sides[0].deck[preview_index].name
        # The queue front is the card that enters the first empty slot on refill.
        battle.sides[0].elixir = 100000
        played = battle.sides[0].deck[hand.slots[0]].name
        self.assertTrue(battle.play_card(0, played, 3500, 10000))
        battle.step()
        self.assertEqual(battle.sides[0].deck[hand.slots[0]].name, preview_name)

    def test_battle_state_next_card_preview_returns_a_card_name(self):
        """The legacy adapter's preview returns the queue front's *name*, not its deck index.

        ``PlayerView.get_next_card`` used to do ``REVERSE_ALIASES.get(queue[0], ...)``
        where ``queue[0]`` is a deck index, so it yielded e.g. ``4`` instead of
        ``"Skeletons"``. Fixed in ``battle_state.py``; this pins it.
        """
        battle_state = BattleState()
        queue_front = battle_state.battle.sides[0].hand.queue[0]
        expected = battle_state.battle.sides[0].deck[queue_front].name
        self.assertEqual(
            battle_state.players[0].get_next_card(),
            REVERSE_ALIASES.get(expected, expected))

    def test_played_slot_lock_is_1000_500_350_ms_at_1x_2x_3x(self):
        # (phase tick, timeline rate, declared next-card cooldown, measured lock ticks)
        cases = ((0, 0, 1000, 20), (2400, 1, 500, 10), (4800, 2, 350, 7))
        for tick, rate, declared_ms, expected_ticks in cases:
            battle = _battle_at_phase(tick)
            self.assertEqual(battle.timeline.rate, rate)
            self.assertEqual(battle.timeline.next_card_cooldown_ms, declared_ms)
            hand = battle.sides[0].hand

            # Prime the cooldown: play, then let the next tick refill the slot.
            first_card = battle.sides[0].deck[hand.slots[0]].name
            self.assertTrue(battle.play_card(0, first_card, 3500, 10000))
            battle.step()
            self.assertEqual(hand.cooldown_ms, declared_ms)

            # Play again while the cooldown has not run out, then time the refill.
            second_card = battle.sides[0].deck[hand.slots[0]].name
            self.assertEqual(hand.cooldown_ms, declared_ms)
            self.assertTrue(battle.play_card(0, second_card, 3500, 10000))
            slot = 0
            self.assertEqual(hand.slots[slot], -1)
            lock_ticks = 0
            while hand.slots[slot] == -1 and lock_ticks < 100:
                battle.step()
                lock_ticks += 1

            self.assertEqual(lock_ticks, expected_ticks,
                             "phase %d lock was %d ticks, expected %d"
                             % (rate, lock_ticks, expected_ticks))
            self.assertEqual(lock_ticks * TICK_MS, declared_ms)

        # The reference says ~2 s at 1x; crsim's timeline says 1000 ms.
        measured_1x = 20 * TICK_MS
        self.assertEqual(measured_1x, 1000)
        self.assertNotEqual(measured_1x, 2000)


if __name__ == "__main__":
    unittest.main()
