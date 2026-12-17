"""The engine measured against the REAL Clash Royale game (not crforge).

Each test pins one real-game rule from docs/REAL_GAME_MECHANICS.md, where the rule, its
number, its source and its confidence are written down. A test whose rule the engine
does not follow yet is marked ``expectedFailure`` with a "real-game mismatch" note, so
the suite stays green while the gap is visible; when the engine is fixed the test
starts passing and ``unittest`` reports it as an unexpected success, which is the cue
to drop the marker.

Levels: every card and tower here is level 11 (Supercell's balance notes and
deckshop.pro quote level 11), unless a test says otherwise.

The match-length tests play empty arenas to the clock, about 20 s each; the class
fixtures share them so each full match runs once.
"""

import os
import sys
import unittest
from math import hypot

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import CARDS

# A known real-game mismatch is an expected failure. Set CRSIM_SHOW_MISMATCHES=1 to run
# them as ordinary tests and see each one's measured engine value in its failure.
if os.environ.get("CRSIM_SHOW_MISMATCHES"):
    def real_game_mismatch(test):
        return test
else:
    real_game_mismatch = unittest.expectedFailure

TICK_MS = 50
SCALE = 10000  # elixir is kept in ten-thousandths


def towers(battle, side):
    found = {}
    for unit in battle.units:
        if unit.side == side and unit.kind in ("king", "princess"):
            found["king" if unit.kind == "king" else unit.slot] = unit
    return found


def battle_of(deck0, deck1, level=11, king_level=11):
    return Battle(decks=((deck0,) * 8, (deck1,) * 8), levels=(level, level),
                  king_levels=(king_level, king_level))


def run_to_end(battle, limit_ticks=8000, before_step=None):
    """Steps an empty-ish match to its end, recording the per-tick elixir gain of side 0."""
    gains = {}
    while not battle.game_over and battle.tick < limit_ticks:
        if before_step is not None:
            before_step(battle)
        before = battle.sides[0].elixir
        if before > 8 * SCALE:
            # Keep the bar off its cap so every tick's regeneration is visible.
            battle.sides[0].elixir = before = SCALE
            battle.sides[1].elixir = SCALE
        battle.step()
        gains[battle.tick - 1] = battle.sides[0].elixir - before
    return gains


def immobile_target(battle, side, card, x, y):
    """Deploys a troop out of every tower's reach and pins it in place."""
    battle.sides[side].elixir = 10 * SCALE
    if not battle.play_card(side, card, x, y):
        raise AssertionError("could not deploy %s" % card)
    battle.step()  # a play is queued; its unit appears on the next step
    unit =[u for u in battle.units if u.side == side and u.kind == "troop"][-1]
    unit.speed_config.speed = 0
    return unit


# ---------------------------------------------------------------------------------------
# Elixir and match clock
# ---------------------------------------------------------------------------------------

class _EqualMatch:
    """An untouched match: equal crowns all the way to the tiebreaker."""
    battle = None
    gains = None

    @classmethod
    def get(cls):
        if cls.battle is None:
            cls.battle = battle_of("Knight", "Knight")
            cls.gains = run_to_end(cls.battle)
        return cls.battle, cls.gains


class ElixirTest(unittest.TestCase):
    """Real game: 2.8 s per elixir, double in the last minute of regulation (from 2:00
    elapsed), triple in the last minute of the 2-minute overtime, cap 10."""

    @classmethod
    def setUpClass(cls):
        cls.battle, cls.gains = _EqualMatch.get()

    def _ms_per_elixir(self, tick):
        gain = self.gains[tick]
        self.assertGreater(gain, 0)
        return SCALE * TICK_MS / gain

    def test_single_elixir_is_one_per_2_8_seconds(self):
        self.assertAlmostEqual(self._ms_per_elixir(500), 2800, delta=30)

    def test_double_elixir_is_one_per_1_4_seconds_from_120_seconds(self):
        self.assertAlmostEqual(self._ms_per_elixir(2398), 2800, delta=30)
        self.assertAlmostEqual(self._ms_per_elixir(2402), 1400, delta=20)

    def test_overtime_first_minute_stays_double(self):
        # 180 s to 240 s: overtime's first minute is still 2x.
        self.assertAlmostEqual(self._ms_per_elixir(3700), 1400, delta=20)
        self.assertAlmostEqual(self._ms_per_elixir(4798), 1400, delta=20)

    def test_triple_elixir_in_the_last_minute_of_overtime(self):
        # 2.8 s / 3 = 0.933 s; the game data's full bar is 9300 ms.
        self.assertAlmostEqual(self._ms_per_elixir(4802), 933, delta=15)

    def test_elixir_caps_at_ten(self):
        battle = battle_of("Knight", "Knight")
        for _ in range(400):
            battle.step()
        self.assertEqual(battle.whole_elixir(0), 10)
        self.assertEqual(battle.sides[0].elixir, 10 * SCALE)

    def test_starting_elixir(self):
        # REAL_GAME_MECHANICS.md E1, reconciled: the "5" of Wikipedia and the wiki is the
        # 2016-17 client's globals START_MANA=5 (apk 1.7.0 / 2.2.1). The live client's
        # Ladder timeline row "Default" says StartingElixir=6 (cr-api-data 2020-02 ..
        # 2023-10, crforge's 16.635.8 tables), and elixir is produced from the first tick,
        # through the LOGIC_BATTLE_START_COOLDOWN (4500 ms) in which no card can be
        # played. So a side holds 6 at 0:00 and 7 (7.60) at the first moment it may
        # deploy - the "seen as starting with 6 or 7" of community guides.
        from crsim.battle import START_COOLDOWN_MS
        battle = battle_of("Knight", "Knight")
        self.assertEqual(battle.whole_elixir(0), 6)
        for _ in range(START_COOLDOWN_MS // TICK_MS):
            battle.step()
        self.assertEqual(battle.sides[0].elixir, 6 * SCALE + 90 * 178)  # 76020
        self.assertEqual(battle.whole_elixir(0), 7)
        self.assertEqual(battle.whole_elixir(1), 7)


class MatchClockTest(unittest.TestCase):
    """Real game: 3:00 regulation; equal crowns go to a 2:00 sudden-death overtime; then a
    tiebreaker in which the side whose weakest tower has the least HP loses; identical
    tower HP is a draw."""

    @classmethod
    def setUpClass(cls):
        cls.equal_battle, _ = _EqualMatch.get()

        # Side 1's left princess is 500 HP down: the tiebreaker must go to side 0.
        cls.lowest = battle_of("Knight", "Knight")
        towers(cls.lowest, 1)["left"].hp.hit_points -= 500
        cls.lowest_overtime_seen = []

        def watch(battle):
            if battle.tick == 5990:
                cls.lowest_overtime_seen.append(battle.game_over)
        run_to_end(cls.lowest, before_step=watch)

    def test_overtime_runs_to_300_seconds_with_equal_crowns(self):
        self.assertEqual(self.lowest_overtime_seen, [False])
        self.assertTrue(self.lowest.tiebreaker)
        self.assertGreaterEqual(self.lowest.time_ms, 300000)

    def test_tiebreaker_the_lowest_tower_loses(self):
        self.assertTrue(self.lowest.game_over)
        self.assertEqual(self.lowest.winner, 0)

    def test_tiebreaker_with_identical_towers_is_a_draw(self):
        # Fixed real-game mismatch: identical tower HP at the tiebreaker is a draw; the engine
        # drained side 0 first, so side 1 always won (winner 1, never None).
        battle = self.equal_battle
        self.assertTrue(battle.game_over)
        self.assertIsNone(battle.winner)

    def test_regulation_ends_at_three_minutes_when_crowns_differ(self):
        battle = battle_of("Knight", "Zap")
        towers(battle, 0)["left"].hp.hit_points = 1
        battle.sides[1].elixir = 10 * SCALE
        battle.play_card(1, "Zap", 3500, 6500)
        while not battle.game_over and battle.tick < 4000:
            battle.step()
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 1)
        self.assertAlmostEqual(battle.time_ms, 180000, delta=100)

    def test_overtime_is_sudden_death(self):
        battle = battle_of("Knight", "Zap")
        while battle.tick < 3700:  # 185 s: overtime
            battle.step()
        self.assertFalse(battle.game_over)
        towers(battle, 0)["right"].hp.hit_points = 1
        battle.sides[1].elixir = 10 * SCALE
        self.assertTrue(battle.play_card(1, "Zap", 14500, 6500))
        for _ in range(10):
            battle.step()
        self.assertTrue(battle.game_over)
        self.assertEqual(battle.winner, 1)


# ---------------------------------------------------------------------------------------
# Crown towers
# ---------------------------------------------------------------------------------------

class CrownTowerStatsTest(unittest.TestCase):
    """Real game (wiki / RoyaleAPI / clasher.us): Princess Tower 0.8 s, range 7.5, hits air
    and ground, level 11 HP 3052 dmg 109, level 15 HP 4424; King Tower 1.0 s, range 7,
    level 11 HP 4824, level 15 HP 7032."""

    def test_princess_tower_hit_points_by_level(self):
        for level, hp in ((11, 3052), (15, 4424)):
            with self.subTest(level=level):
                battle = battle_of("Knight", "Knight", level, level)
                self.assertEqual(towers(battle, 0)["left"].hp.hit_points, hp)

    def test_king_tower_hit_points_by_level(self):
        for level, hp in ((11, 4824), (15, 7032)):
            with self.subTest(level=level):
                battle = battle_of("Knight", "Knight", level, level)
                self.assertEqual(towers(battle, 0)["king"].hp.hit_points, hp)

    def test_tower_rows_range_hit_speed_and_air(self):
        princess = CARDS["PrincessTower"]
        king = CARDS["KingTower"]
        self.assertEqual((princess["range"], princess["hit_speed"]), (7500, 800))
        self.assertEqual((king["range"], king["hit_speed"]), (7000, 1000))
        self.assertTrue(princess["attacks_air"])
        self.assertTrue(king["attacks_air"])


class _KnightWalk:
    """A level-11 Knight (side 1) walked into side 0's left Princess Tower."""
    log = None

    @classmethod
    def get(cls):
        if cls.log is not None:
            return cls.log
        battle = battle_of("Knight", "Knight")
        battle.play_card(1, "Knight", 3500, 20500)
        tower = towers(battle, 0)["left"]
        log = {"first_move": None, "tower_hits": [], "knight_hits": [], "stop_distance": None,
               "king_hold_fire": None}
        battle.step()  # the play is queued; the Knight appears on this step
        knight =[u for u in battle.units if u.side == 1 and u.kind == "troop"][0]
        last_pos = (knight.entity.x, knight.entity.y)
        last_hp = knight.hp.hit_points
        last_tower = tower.hp.hit_points
        arrived = None
        for _ in range(380):
            battle.step()
            if knight.dead:
                break
            pos = (knight.entity.x, knight.entity.y)
            if pos != last_pos and log["first_move"] is None:
                log["first_move"] = battle.tick
            if pos == last_pos and log["first_move"] is not None and arrived is None:
                arrived = battle.tick - 1
                log["arrived"] = arrived
                log["stop_distance"] = hypot(pos[0] - tower.entity.x, pos[1] - tower.entity.y)
            last_pos = pos
            if knight.hp.hit_points != last_hp:
                log["knight_hits"].append((battle.tick, last_hp - knight.hp.hit_points))
                last_hp = knight.hp.hit_points
            if tower.hp.hit_points != last_tower:
                log["tower_hits"].append((battle.tick, last_tower - tower.hp.hit_points))
                last_tower = tower.hp.hit_points
        log["king_hold_fire"] = towers(battle, 0)["king"].hold_fire
        cls.log = log
        return log


class TowerVersusKnightTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.log = _KnightWalk.get()

    def test_princess_tower_shot_is_109_at_level_11(self):
        self.assertTrue(self.log["knight_hits"])
        self.assertEqual({d for _, d in self.log["knight_hits"]}, {109})

    def test_princess_tower_fires_every_0_8_seconds_on_a_still_target(self):
        still = [t for t, _ in self.log["knight_hits"] if t > self.log["arrived"] + 20]
        gaps = {b - a for a, b in zip(still, still[1:])}
        self.assertEqual(gaps, {800 // TICK_MS})

    def test_king_stays_asleep_while_only_a_princess_is_hit(self):
        self.assertTrue(self.log["king_hold_fire"])


class KingActivationTest(unittest.TestCase):
    """Real game: the King Tower wakes when a Princess Tower falls or when the King itself
    takes damage (any damage, including a spell)."""

    def test_losing_a_princess_wakes_the_king(self):
        battle = battle_of("Knight", "Zap")
        king = towers(battle, 0)["king"]
        towers(battle, 0)["left"].hp.hit_points = 1
        battle.sides[1].elixir = 10 * SCALE
        battle.play_card(1, "Zap", 3500, 6500)
        for _ in range(120):
            battle.step()
        self.assertFalse(king.hold_fire)

    def test_a_spell_on_the_king_wakes_the_king(self):
        battle = battle_of("Knight", "Zap")
        king = towers(battle, 0)["king"]
        battle.sides[1].elixir = 10 * SCALE
        self.assertTrue(battle.play_card(1, "Zap", 9000, 3000))
        for _ in range(120):
            battle.step()
        self.assertLess(king.hp.hit_points, 4824)
        self.assertFalse(king.hold_fire)


# ---------------------------------------------------------------------------------------
# Troop timing and range
# ---------------------------------------------------------------------------------------

class TroopTimingTest(unittest.TestCase):
    """Real game (wiki, RoyaleAPI "Secret Stats"): deploy time 1 s for most troops; the
    first hit lands (hit time - load time) after the target is in range; then one hit per
    hit time; melee and ranged reach is measured edge to edge."""

    @classmethod
    def setUpClass(cls):
        cls.log = _KnightWalk.get()

    def test_knight_deploy_time_is_one_second(self):
        # The play is at tick 0; one tick of 50 ms is the engine's grain.
        self.assertAlmostEqual(self.log["first_move"] * TICK_MS, 1000, delta=TICK_MS)

    def test_knight_level_11_damage_is_202(self):
        self.assertEqual({d for _, d in self.log["tower_hits"]}, {202})

    def test_knight_hit_speed_is_1_2_seconds(self):
        hits = [t for t, _ in self.log["tower_hits"]]
        self.assertGreaterEqual(len(hits), 3)
        self.assertEqual({b - a for a, b in zip(hits, hits[1:])}, {1200 // TICK_MS})

    def test_knight_first_hit_is_hit_time_minus_load_time(self):
        first = self.log["tower_hits"][0][0]
        waited = (first - self.log["arrived"]) * TICK_MS
        self.assertAlmostEqual(waited, 1200 - 700, delta=TICK_MS)

    def test_melee_range_is_edge_to_edge(self):
        # Tower radius 1000 + Knight radius 500 + range 1200 = 2700 centre to centre,
        # within one step of walking (60 units a tick).
        self.assertAlmostEqual(self.log["stop_distance"], 2700, delta=60)

    def test_deploy_times_from_card_rows(self):
        self.assertEqual(CARDS["Knight"]["deploy_time"], 1000)
        self.assertEqual(CARDS["Golem"]["deploy_time"], 3000)


# ---------------------------------------------------------------------------------------
# Spells
# ---------------------------------------------------------------------------------------

def spell_tower_damage(card):
    battle = battle_of("Knight", card)
    battle.sides[1].elixir = 10 * SCALE
    tower = towers(battle, 0)["left"]
    before = tower.hp.hit_points
    if not battle.play_card(1, card, 3500, 9000 if card == "Log" else 6500):
        raise AssertionError("could not cast %s" % card)
    for _ in range(400):
        battle.step()
    return before - tower.hp.hit_points


def spell_troop_damage(card):
    battle = battle_of("Golem", card)
    golem = immobile_target(battle, 0, "Golem", 9000, 13000)
    for _ in range(70):
        battle.step()
    before = golem.hp.hit_points
    battle.sides[1].elixir = 10 * SCALE
    y = golem.entity.y + (2500 if card == "Log" else 0)
    if not battle.play_card(1, card, golem.entity.x, y):
        raise AssertionError("could not cast %s" % card)
    for _ in range(200):
        battle.step()
    return before - golem.hp.hit_points


# Official level-11 Crown Tower damage: Supercell "June Balance Changes 2026" (after
# values) and "September Balance Changes 2026" (Fireball 172 -> 159).
CROWN_TOWER_DAMAGE = {
    "Fireball": 159, "Arrows": 75, "Zap": 48, "Log": 35, "Rocket": 342, "Lightning": 265,
    "Poison": 168, "Earthquake": 147, "Freeze": 37, "Snowball": 45, "Rage": 45,
}


class SpellCrownTowerDamageTest(unittest.TestCase):

    def _check(self, card):
        self.assertEqual(spell_tower_damage(card), CROWN_TOWER_DAMAGE[card])

    def test_fireball(self):
        self._check("Fireball")

    def test_arrows(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Arrows")

    def test_zap(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Zap")

    def test_log(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Log")

    def test_rocket(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Rocket")

    def test_lightning(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Lightning")

    def test_poison(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Poison")

    def test_earthquake(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Earthquake")

    def test_freeze(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Freeze")

    def test_giant_snowball(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Snowball")

    def test_rage(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Rage")


class SpellTroopDamageTest(unittest.TestCase):
    """Level-11 spell damage to a troop (deckshop.pro, "Friendly level 11")."""

    def _check(self, card, expected):
        self.assertAlmostEqual(spell_troop_damage(card), expected, delta=expected * 0.02)

    def test_fireball_688(self):
        self._check("Fireball", 688)

    def test_rocket_1484(self):
        self._check("Rocket", 1484)

    def test_zap_192(self):
        self._check("Zap", 192)

    def test_arrows_366(self):
        self._check("Arrows", 366)

    def test_giant_snowball_179(self):
        self._check("Snowball", 179)

    def test_log_268(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Log", 268)

    def test_lightning_1057(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Lightning", 1057)

    def test_poison_736(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self._check("Poison", 736)


class StatusDurationTest(unittest.TestCase):

    def _frozen_ms(self, card):
        battle = battle_of("Knight", card)
        battle.sides[0].elixir = battle.sides[1].elixir = 10 * SCALE
        battle.play_card(0, "Knight", 9000, 10000)
        for _ in range(40):
            battle.step()
        knight = [u for u in battle.units if u.card == "Knight"][0]
        battle.play_card(1, card, knight.entity.x, knight.entity.y)
        moved = []
        last = (knight.entity.x, knight.entity.y)
        for _ in range(140):
            battle.step()
            pos = (knight.entity.x, knight.entity.y)
            moved.append(pos != last)
            last = pos
        first_still = moved.index(False)
        return (moved.index(True, first_still) - first_still) * TICK_MS

    def test_freeze_lasts_3_5_seconds(self):
        # Fixed 2026-12: spell rows read the shipped AEO/BUFF/PROJECTILE tables.
        self.assertAlmostEqual(self._frozen_ms("Freeze"), 3500, delta=TICK_MS)

    def test_zap_stun_is_half_a_second(self):
        self.assertAlmostEqual(self._frozen_ms("Zap"), 500, delta=TICK_MS)


# ---------------------------------------------------------------------------------------
# Knockback, buildings
# ---------------------------------------------------------------------------------------

class KnockbackTest(unittest.TestCase):
    """Real game: Fireball knocks light troops back; heavy troops (Giant, Golem, P.E.K.K.A,
    Mega Knight, ...) ignore knockback."""

    def _displacement(self, card):
        battle = battle_of(card, "Fireball")
        unit = immobile_target(battle, 0, card, 9000, 13000)
        for _ in range(70):
            battle.step()
        start = (unit.entity.x, unit.entity.y)
        battle.sides[1].elixir = 10 * SCALE
        battle.play_card(1, "Fireball", unit.entity.x, unit.entity.y + 1000)
        for _ in range(80):
            battle.step()
        return hypot(unit.entity.x - start[0], unit.entity.y - start[1])

    def test_fireball_pushes_a_knight(self):
        self.assertGreater(self._displacement("Knight"), 500)

    def test_fireball_does_not_push_a_giant(self):
        self.assertEqual(self._displacement("Giant"), 0)


class ElixirCollectorTest(unittest.TestCase):

    def test_elixir_collector_produces_elixir(self):
        # Fixed real-game mismatch: the Elixir Collector pumps 1 elixir every 9-15 s (15 s
        # since Oct 2026) for 110 s; the engine never read mana_collect_amount /
        # mana_generate_time_ms, so a Collector only cost its 6 elixir.
        def total(with_collector):
            battle = battle_of("ElixirCollector", "Knight")
            if with_collector:
                self.assertTrue(battle.play_card(0, "ElixirCollector", 9000, 5000))
            banked = 0
            for _ in range(1200):  # 60 s
                if battle.sides[0].elixir > 8 * SCALE:
                    battle.sides[0].elixir -= 5 * SCALE
                    banked += 5 * SCALE
                battle.step()
            return battle.sides[0].elixir + banked
        cost = 6 * SCALE
        self.assertGreaterEqual(total(True) + cost - total(False), 3 * SCALE)


if __name__ == "__main__":
    unittest.main()
