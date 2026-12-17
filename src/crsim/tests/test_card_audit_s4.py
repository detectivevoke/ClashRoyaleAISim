"""Card audit, slice 4 of 6: Little Prince .. Rage, measured against the REAL game.

The slice is the cards of src/crsim/data/real_game/real_game_stats.json sorted by
display name, entries 72-96 (25 cards). Every fact here is written down, with its
source and confidence, in the development notes.

Real values come from the checked-in real-game snapshot (Fandom wiki "Cards" table and
card pages, revision dates in the JSON, retrieved 2026-11-30; Version History for the
2026-10-05 balance change), plus web-search snippets for mechanics the snapshot does
not hold (cited in the doc). Level 11 throughout (tournament standard).

Engine values are MEASURED through the public API: a card is played with
``Battle.play_card`` (or made with ``Battle._spawn`` when it cannot be played), a
frozen high-HP dummy stands in range, and the dummy's HP drops, the shots the card
fires and the bodies it makes are recorded tick by tick. The arena spots keep every
crown tower out of the fight (side 0 plays at y 13000, the dummy stands beyond the
river, out of the side-0 Princess Towers' 7.5 tiles).

A fact the engine gets wrong is an expected failure whose docstring starts with
"real-game mismatch: <what>, real <x> vs engine <y>". Set CRSIM_SHOW_MISMATCHES=1 to
run them as plain tests and see each measured engine value.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle

if os.environ.get("CRSIM_SHOW_MISMATCHES"):
    def real_game_mismatch(test):
        return test
else:
    real_game_mismatch = unittest.expectedFailure

Y0 = 13000           # side 0's deploy row: no crown tower reaches it or the dummy
FROZEN_MS = 10 ** 7  # a waiting body: targetable, never moves or attacks
BIG_HP = 10 ** 6
ELIXIR = 100000


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def battle(card0, card1="Golem", event_cards=False):
    deck0 = (card0,) + tuple(c for c in ("Knight", "Golem", "Skeletons", "Cannon",
                                         "Archers", "Giant", "Zap", "Arrows")
                             if c != card0)[:7]
    deck1 = (card1,) + tuple(c for c in ("Knight", "Golem", "Skeletons", "Cannon",
                                         "Archers", "Giant", "Zap", "Arrows")
                             if c != card1)[:7]
    return Battle(decks=(deck0, deck1), event_cards=event_cards)


def play(b, side, card, x, y):
    b.sides[side].elixir = ELIXIR
    b.sides[side].hand.slots[0] = b._deck_index(side, card)
    return b.play_card(side, card, x, y)


def bodies(b, side, row=None):
    return [u for u in b.units if u.side == side and u.kind not in ("king", "princess")
            and not u.dead and (row is None or u.row == row)]


def frozen(b, side, card, x, y, hp=BIG_HP):
    b._spawn(side, card, x, y, wait_ms=FROZEN_MS)
    unit = bodies(b, side)[-1]
    if hp is not None:
        unit.hp.hit_points = unit.hp.maximum = hp
        unit.hp.team_pools = [hp, hp]
    return unit


def tower(b, side, slot):
    return [u for u in b.units if u.side == side and getattr(u, "slot", None) == slot][0]


def hp_of(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def record(b, target, ticks, t0, side=0):
    """Steps ``ticks``; returns (HP drops of ``target``, shots ``side`` fired), timed from t0."""
    drops, shots, seen = [], [], set()
    last = hp_of(target)
    for _ in range(ticks):
        b.step()
        for p in b.projectiles:
            if p.id not in seen and getattr(p.owner, "side", None) == side:
                seen.add(p.id)
                shots.append(b.time_ms - t0)
        now = hp_of(target)
        if now != last:
            drops.append((b.time_ms - t0, last - now))
        last = now
    return drops, shots


_MEASURED = {}


def measured(card, ticks=200):
    """Plays ``card`` at (9000, Y0) and stands a frozen Golem just inside its range."""
    key = (card, ticks)
    if key not in _MEASURED:
        b = battle(card)
        assert play(b, 0, card, 9000, Y0), card
        t0 = b.time_ms
        b.step()
        mine = bodies(b, 0)
        unit = mine[0]
        reach = unit.config.range + unit.entity.collision_radius + 750 - 100
        dummy = frozen(b, 1, "Golem", 9000, Y0 + reach)
        drops, shots = record(b, dummy, ticks, t0)
        _MEASURED[key] = dict(unit=unit, count=len(mine), rows=[m.row for m in mine],
                              drops=drops, shots=shots)
    return _MEASURED[key]


def walked_tiles_per_second(card, ms=3000):
    b = battle(card)
    assert play(b, 0, card, 3500, 9000)
    b.step()
    unit = bodies(b, 0)[0]
    for _ in range(40):
        b.step()
    y0, t0 = unit.entity.y, b.time_ms
    while b.time_ms - t0 < ms:
        b.step()
    return (unit.entity.y - y0) / (b.time_ms - t0)


# ---------------------------------------------------------------------------
# Real level-11 values
# ---------------------------------------------------------------------------
# card key: hp, damage per hit, hit speed ms, play-to-first-hit ms (deploy + first hit;
# for a ranged unit the shot's release), range (game units), targets (air, ground),
# bodies, wiki speed number (None: building).
REAL = {
    "LittlePrince": dict(hp=698, dmg=104, hit=1200, first=1000 + 400, range=5500,
                         air=True, ground=True, count=1, speed=60, ranged=True),
    "RageBarbarian": dict(hp=1282, dmg=256, hit=800, first=1000 + 400, range=700,
                          air=False, ground=True, count=1, speed=120),
    "EliteArcher": dict(hp=529, dmg=135, hit=1100, first=1000 + 700, range=7000,
                        air=True, ground=True, count=1, speed=60, ranged=True),
    # spawn: the landing damage (430) now lands first on main; the dmg/hit facts
    # measure his normal swings after it (MegaKnightTest covers the landing).
    "MegaKnight": dict(hp=3993, dmg=268, hit=1700, first=None, range=1200,
                       air=False, ground=True, count=1, speed=60, spawn=430),
    "MegaMinion": dict(hp=837, dmg=312, hit=1500, first=1000 + 400, range=1600,
                       air=True, ground=True, count=1, speed=60, ranged=True),
    "MightyMiner": dict(hp=2250, dmg=43, hit=400, first=None, range=1600,
                        air=False, ground=True, count=1, speed=60),
    "Miner": dict(hp=1210, dmg=194, hit=1300, first=None, range=1200,
                  air=False, ground=True, count=1, speed=90),
    "MiniPekka": dict(hp=1390, dmg=755, hit=1600, first=1000 + 500, range=800,
                      air=False, ground=True, count=1, speed=90),
    # first=None: the six bodies stand in a ring, so the first shot depends on how
    # far the nearest body is from the dummy, not on the card's first-hit time.
    "MinionHorde": dict(hp=230, dmg=107, hit=1200, first=None, range=2500,
                        air=True, ground=True, count=6, speed=90, ranged=True),
    "Minions": dict(hp=230, dmg=107, hit=1200, first=1000 + 500, range=2500,
                    air=True, ground=True, count=3, speed=90, ranged=True),
    "Monk": dict(hp=2214, dmg=140, hit=800, first=1000 + 200, range=1200,
                 air=False, ground=True, count=1, speed=60),
    "Mortar": dict(hp=1369, dmg=266, hit=4700, first=3500 + 1000, range=11500,
                   air=False, ground=True, count=1, speed=None, ranged=True, ticks=400),
    "WitchMother": dict(hp=529, dmg=133, hit=1000, first=1000 + 300, range=5500,
                        air=True, ground=True, count=1, speed=60, ranged=True),
    "Musketeer": dict(hp=721, dmg=217, hit=1000, first=1000 + 700, range=6000,
                      air=True, ground=True, count=1, speed=60, ranged=True),
    "DarkWitch": dict(hp=906, dmg=314, hit=1300, first=1000 + 750, range=1600,
                      air=False, ground=True, count=1, speed=60),
    "Pekka": dict(hp=3760, dmg=842, hit=1800, first=1000 + 500, range=1200,
                  air=False, ground=True, count=1, speed=45),
    "Phoenix": dict(hp=1052, dmg=217, hit=1000, first=1000 + 500, range=1600,
                    air=True, ground=True, count=1, speed=60),
    "Prince": dict(hp=1920, dmg=391, hit=1400, first=1000 + 500, range=1600,
                   air=False, ground=True, count=1, speed=60),
    "Princess": dict(hp=261, dmg=168, hit=3000, first=1200 + 300, range=9000,
                     air=True, ground=True, count=1, speed=60, ranged=True),
}

# (card, fact) -> "real-game mismatch: ..." for the facts the engine gets wrong today.
MISMATCH = {
    ("Phoenix", "first"): "real-game mismatch: Phoenix first hit, real 0.5 s (wiki page) "
                          "vs engine 0.6 s (shipped table; low confidence, wiki side)",
    # ("Miner", "walk") fixed by troop-mech-b: the surfaced Miner walks on at Fast.
}


def _fact_test(card, fact):
    real = REAL[card]

    def test(self):
        m = measured(card, ticks=real.get("ticks", 200))
        if real.get("spawn") and m["drops"] and m["drops"][0][1] == real["spawn"]:
            m = dict(m, drops=m["drops"][1:])
        unit = m["unit"]
        if fact == "hp":
            self.assertEqual(unit.hp.maximum, real["hp"])
        elif fact == "count":
            self.assertEqual(m["count"], real["count"])
        elif fact == "range":
            self.assertEqual(unit.config.range, real["range"])
        elif fact == "targets":
            self.assertEqual((unit.config.attacks_air, unit.config.attacks_ground),
                             (real["air"], real["ground"]))
        elif fact == "speed":
            self.assertEqual(unit.speed_config.speed, real["speed"])
        elif fact == "dmg":
            self.assertTrue(m["drops"], "no damage dealt to the dummy")
            self.assertEqual(m["drops"][0][1], real["dmg"])
        elif fact == "hit":
            if real.get("ranged") and m["count"] == 1:
                times = m["shots"]
            elif m["count"] == 1 and card == "Monk":
                # The Monk's hits vary (140, 140, 422 combo); every drop is his.
                times = [t for t, _ in m["drops"]]
            elif m["count"] == 1:
                # Only the card's own hits (a Night Witch's Bats hit the dummy too).
                times = [t for t, d in m["drops"] if d == m["drops"][0][1]]
            else:
                # Several bodies: one body's cadence is its row's hit speed.
                self.assertEqual(unit.config.hit_speed, real["hit"])
                return
            self.assertGreaterEqual(len(times), 3)
            self.assertEqual(times[2] - times[1], real["hit"])
        elif fact == "first":
            first = (m["shots"] if real.get("ranged") else [t for t, _ in m["drops"]])[0]
            self.assertAlmostEqual(first, real["first"], delta=50)
        elif fact == "walk":
            # The wiki publishes the speed number, not tiles/s. The engine spends
            # the number as game units per 50 ms tick (60 -> 1.2 tiles/s); see
            # docs/REAL_GAME_MECHANICS.md U6 and the doc for this audit.
            self.assertAlmostEqual(walked_tiles_per_second(card), real["speed"] / 50,
                                   delta=0.05)
    reason = MISMATCH.get((card, fact))
    test.__name__ = "test_%s_%s" % (card, fact)
    test.__doc__ = reason or "%s %s matches the real game" % (card, fact)
    return real_game_mismatch(test) if reason else test


class MeasuredStatsTest(unittest.TestCase):
    """HP, damage, hit speed, first hit, range, targets, bodies, speed per troop."""


for _card, _real in REAL.items():
    for _fact in ("hp", "dmg", "hit", "first", "range", "targets", "count", "speed", "walk"):
        if _fact == "first" and _real["first"] is None:
            continue
        if _fact in ("speed", "walk") and _real["speed"] is None:
            continue
        if _fact == "walk" and _card == "Prince":
            continue  # the Prince charges (Very Fast) after 2.5 tiles: PrinceTest
        setattr(MeasuredStatsTest, "test_%s_%s" % (_card, _fact), _fact_test(_card, _fact))


# ---------------------------------------------------------------------------
# Special mechanics, card by card
# ---------------------------------------------------------------------------

class LittlePrinceTest(unittest.TestCase):

    def test_attack_speed_ramps_while_he_keeps_shooting(self):
        """real-game mismatch: Little Prince ramps 1.2 s -> 0.6 s -> 0.4 s (stage 2 after
        3 shots, stage 3 after 6, Nov 2023 notes), real 0.4 s by the 8th shot vs engine
        a flat 1.2 s."""
        shots = measured("LittlePrince", ticks=300)["shots"]
        self.assertGreaterEqual(len(shots), 9)
        self.assertLessEqual(shots[8] - shots[7], 600)

    def test_royal_rescue_ability_is_available(self):
        """real-game mismatch: Little Prince's Royal Rescue (Guardienne charge, 1 elixir
        ability), real available vs engine refused (no champion ability row)."""
        unit = measured("LittlePrince")["unit"]
        self.assertTrue(unit.battle.activate_ability(unit.id))


class LumberjackTest(unittest.TestCase):

    def test_drops_a_rage_where_he_dies(self):
        """Lumberjack drops a Rage (+30%, 5.5 s, radius 3) on death. The engine drops
        the RageBarbarianBottle (500 ms deploy, the bottle's fall) whose death area
        effect is the BarbarianRage zone, so the zone is up 11 ticks after the death;
        this test used to stop looking at 10 and read the bottle as "nothing"."""
        b = battle("RageBarbarian")
        play(b, 0, "RageBarbarian", 9000, 8000)
        for _ in range(40):
            b.step()
        jack = bodies(b, 0, "RageBarbarian")[0]
        jack.hp.hit_points = 0
        jack.hp.team_pools = [0, 0]
        for _ in range(20):
            b.step()
        self.assertTrue(jack.dead)
        self.assertTrue([z for z in b.zones if z.side == 0])


class MagicArcherTest(unittest.TestCase):

    # Fixed by troop-mech-b (was a real-game mismatch).
    def test_the_arrow_pierces_to_a_body_behind_the_target(self):
        """real-game mismatch: Magic Archer's arrow flies on for 11 tiles and hits every
        enemy in its line, real the body 3 tiles behind the target is hit vs engine
        only the target is hit."""
        b = battle("EliteArcher")
        play(b, 0, "EliteArcher", 9000, Y0)
        t0 = b.time_ms
        b.step()
        front = frozen(b, 1, "Golem", 9000, Y0 + 6000)
        back = frozen(b, 1, "Knight", 9000, Y0 + 9000)
        record(b, front, 120, t0)
        self.assertLess(hp_of(front), BIG_HP)
        self.assertLess(hp_of(back), BIG_HP)


class MegaKnightTest(unittest.TestCase):

    def test_landing_deals_430_spawn_damage(self):
        """Mega Knight's spawn (landing) damage, real 430. Was a mismatch (engine none,
        MegaKnightAppear not ported); main now deals it."""
        b = battle("MegaKnight")
        play(b, 0, "MegaKnight", 9000, Y0)
        t0 = b.time_ms
        b.step()
        dummy = frozen(b, 1, "Golem", 9000, Y0 + 1900)
        drops, _ = record(b, dummy, 30, t0)
        self.assertTrue(drops)
        self.assertLessEqual(drops[0][0], 1100)
        self.assertEqual(drops[0][1], 430)

    def test_jump_hit_deals_537(self):
        """real-game mismatch: Mega Knight jump damage, real 537 vs engine 1136
        (dash_damage 444 scaled on the Common curve)."""
        b = battle("MegaKnight")
        play(b, 0, "MegaKnight", 9000, 9000)
        t0 = b.time_ms
        b.step()
        dummy = frozen(b, 1, "Golem", 9000, 9000 + 5500)
        drops, _ = record(b, dummy, 120, t0)
        self.assertTrue(drops)
        self.assertEqual(drops[0][1], 537)


class MightyMinerTest(unittest.TestCase):

    def _drops(self):
        return measured("MightyMiner", ticks=300)["drops"]

    # Re-pinned 2026-12-01 (data-shipped): the ramp reads the shipped row's
    # VariableDamageTime1 2000 (wiki "Damage Charge 2 sec"; the 2023 row said
    # 2250). The stage clock runs from the lock-on, which is 400 ms before the
    # first hit, so four stage-one hits land and the fifth, 1.6 s after the
    # first, is already stage two.
    def test_stage_one_is_43_every_0_4_s(self):
        drops = self._drops()
        self.assertEqual([d for _, d in drops[:5]], [43] * 4 + [204])
        self.assertEqual(drops[1][0] - drops[0][0], 400)

    def test_the_drill_changes_stage_after_2_s(self):
        drops = self._drops()
        first_stage_two = [t for t, d in drops if d != 43][0]
        self.assertEqual(first_stage_two - drops[0][0], 1600)

    def test_stage_two_hit_is_204(self):
        """real-game mismatch: Mighty Miner stage-2 hit, real 204 vs engine 512."""
        self.assertIn(204, [d for _, d in self._drops()])

    def test_stage_three_hit_is_409(self):
        """real-game mismatch: Mighty Miner stage-3 hit, real 409 (1022 DPS) vs engine
        1024 per hit (the engine deals the DPS figure every 0.4 s)."""
        self.assertEqual(max(d for _, d in self._drops()), 409)

    def test_explosive_escape_ability_is_available(self):
        """real-game mismatch: Mighty Miner's Explosive Escape (1 elixir, bomb 332),
        real available vs engine refused (no champion ability row)."""
        unit = measured("MightyMiner")["unit"]
        self.assertTrue(unit.battle.activate_ability(unit.id))


class MinerTest(unittest.TestCase):

    def test_can_be_played_on_the_enemy_side(self):
        """Miner deploys anywhere in the arena. Was a mismatch (play_card refused every
        enemy-half tile); main now allows it. The surfacing row is checked too, so an
        enemy-half drop pulled back to our side cannot pass."""
        for x, y in ((3500, 23000), (9000, 22000), (5000, 20000)):
            b = battle("Miner")
            self.assertTrue(play(b, 0, "Miner", x, y), (x, y))
            for _ in range(60):
                b.step()
            miner = bodies(b, 0, "Miner")[0]
            self.assertGreater(miner.entity.y, 17000, (x, y))

    def test_crown_tower_hit_is_a_fifth(self):
        """The shipped -80: 39 of 194 (62 of 310 at level 16 in the recorded games of
        November 2026, docs/AI.md; the wiki's 48 is the older -75). Made in
        reach with _spawn because play_card refuses the enemy half."""
        b = battle("Miner")
        target = tower(b, 1, "left")
        b._spawn(0, "Miner", 3500, 23700)
        drops, _ = record(b, target, 120, b.time_ms)
        self.assertTrue(drops)
        self.assertEqual(drops[0][1], 39)


class MinionGiantTest(unittest.TestCase):
    """Minion Giant (Rare, 4 elixir): a flying-looking giant that targets buildings."""

    def test_can_be_played_for_4_elixir(self):
        """real-game mismatch: Minion Giant cost, real 4 vs engine unplayable (no cost
        row; cost 99)."""
        b = battle("MinionGiant")
        self.assertTrue(play(b, 0, "MinionGiant", 9000, Y0))
        self.assertEqual(b.sides[0].spent, 4 * 10000)

    def _giant(self):
        b = battle("Knight")
        b._spawn(0, "MinionGiant", 9000, Y0)
        return b, bodies(b, 0, "MinionGiant")[0]

    def test_hp_is_1817(self):
        _, giant = self._giant()
        self.assertEqual(giant.hp.maximum, 1817)

    def test_hit_speed_is_1_7_s(self):
        """Version History 2026-10-05: 1.5 s -> 1.7 s."""
        _, giant = self._giant()
        self.assertEqual(giant.config.hit_speed, 1700)

    def test_range_is_4_tiles(self):
        _, giant = self._giant()
        self.assertEqual(giant.config.range, 4000)

    def test_targets_only_buildings(self):
        """real-game mismatch: Minion Giant targets, real buildings only vs engine any
        ground unit (the generator drops TargetOnlyBuildings)."""
        b, _ = self._giant()
        frozen(b, 1, "Knight", 9000, Y0 + 3000)
        _, shots = record(b, bodies(b, 1)[-1], 100, b.time_ms)
        self.assertEqual(shots, [], "fired at a troop")

    @real_game_mismatch
    def test_damage_is_168(self):
        """real-game mismatch: Minion Giant damage, real 168 vs engine 0
        (MinionGiant_Projectile carries no damage)."""
        b, giant = self._giant()
        cannon = frozen(b, 1, "Cannon", 9000, Y0 + 4000)
        drops, _ = record(b, cannon, 100, b.time_ms)
        self.assertTrue(drops)
        self.assertEqual(drops[0][1], 168)


class MirrorTest(unittest.TestCase):

    def _mirror_after_knight(self):
        b = Battle(decks=(("Knight", "Mirror") + ("Golem",) * 6, ("Golem",) * 8))
        b.sides[0].elixir = ELIXIR
        b.sides[0].hand.slots = [0, 1, 2, 3]
        b.sides[0].hand.queue = [4, 5, 6, 7]
        self.assertTrue(b.play_card(0, "Knight", 9000, 8000))
        b.step()
        self.assertTrue(b.play_card(0, "Mirror", 9000, 10000))
        for _ in range(10):
            b.step()
        return b

    def test_costs_the_last_card_plus_one(self):
        b = self._mirror_after_knight()
        self.assertEqual(b.sides[0].spent, (3 + 4) * 10000)

    def test_the_repeat_is_one_level_higher(self):
        knights = bodies(self._mirror_after_knight(), 0, "Knight")
        self.assertEqual(sorted(k.level for k in knights), [11, 12])


class MonkTest(unittest.TestCase):

    # Fixed by troop-mech-b (was a real-game mismatch).
    def test_every_third_hit_is_a_422_combo(self):
        """real-game mismatch: Monk's third hit is a combo (422 at level 11, knockback),
        real 422 vs engine a flat 140."""
        drops = measured("Monk")["drops"]
        self.assertEqual(drops[2][1], 422)

    def test_pensive_protection_ability_is_available(self):
        """real-game mismatch: Monk's Pensive Protection (damage reduction, reflects
        projectiles), real available vs engine refused (no champion ability row)."""
        unit = measured("Monk")["unit"]
        self.assertTrue(unit.battle.activate_ability(unit.id))


class MortarTest(unittest.TestCase):

    def test_splash_radius_is_2_tiles(self):
        b = battle("Mortar")
        play(b, 0, "Mortar", 9000, Y0)
        t0 = b.time_ms
        b.step()
        aim = frozen(b, 1, "Golem", 9000, Y0 + 9000)
        near = frozen(b, 1, "Knight", 9000 + 1900 + 500, Y0 + 9000)  # edge inside 2 tiles
        far = frozen(b, 1, "Knight", 9000 - 2200 - 500, Y0 + 9000)   # edge outside
        record(b, aim, 140, t0)
        self.assertLess(hp_of(aim), BIG_HP)
        self.assertLess(hp_of(near), BIG_HP)
        self.assertEqual(hp_of(far), BIG_HP)

    def test_does_not_fire_inside_its_minimum_range(self):
        # Played on a tile centre (9500, 12500) the deploy mask keeps: the symmetric
        # snap moves a (9000, 13000) drop to (9500, 13500), from where the Mortar
        # reaches an enemy Princess Tower and the "no shots" check would see those.
        b = battle("Mortar")
        play(b, 0, "Mortar", 9500, Y0 - 500)
        t0 = b.time_ms
        b.step()
        close = frozen(b, 1, "Knight", 9500, Y0 - 500 + 2500)
        _, shots = record(b, close, 200, t0)
        self.assertEqual(shots, [])

    def test_lives_30_seconds(self):
        b = battle("Mortar")
        play(b, 0, "Mortar", 9000, Y0)
        b.step()
        mortar = bodies(b, 0, "Mortar")[0]
        while b.time_ms < 3500 + 29500:
            b.step()
        self.assertFalse(mortar.dead)
        while b.time_ms < 3500 + 31000:
            b.step()
        self.assertTrue(mortar.dead)


class MotherWitchTest(unittest.TestCase):

    def _cursed_kill(self):
        b = battle("WitchMother", "Skeletons")
        play(b, 0, "WitchMother", 9000, Y0)
        b.step()
        victim = frozen(b, 1, "Skeleton", 9000, Y0 + 5000, hp=None)
        before = {u.id for u in bodies(b, 0)}
        for _ in range(80):
            b.step()
        self.assertTrue(victim.dead)
        return [u for u in bodies(b, 0) if u.id not in before]

    # Fixed by troop-mech-b (was a real-game mismatch).
    def test_a_cursed_troop_that_dies_becomes_a_cursed_hog_for_her_side(self):
        """real-game mismatch: Mother Witch's curse (5 s), real a cursed troop that dies
        turns into a Cursed Hog for her side vs engine nothing appears."""
        self.assertTrue(self._cursed_kill(), "no Cursed Hog appeared")

    # Fixed by troop-mech-b (was a real-game mismatch).
    def test_the_cursed_hog_has_629_hp_and_targets_buildings(self):
        """real-game mismatch: Cursed Hog, real 629 HP, buildings only vs engine none."""
        new = self._cursed_kill()
        self.assertTrue(new, "no Cursed Hog appeared")
        hog = new[0]
        self.assertEqual(hog.hp.maximum, 629)
        self.assertTrue(hog.config.target_only_buildings)


class NightWitchTest(unittest.TestCase):

    def _spawns(self):
        b = battle("DarkWitch")
        play(b, 0, "DarkWitch", 9000, 8000)
        t0 = b.time_ms
        seen, out = set(), []
        for _ in range(260):
            b.step()
            for u in bodies(b, 0):
                if u.id not in seen:
                    seen.add(u.id)
                    out.append((b.time_ms - t0, u.row))
        return b, out

    def test_two_bats_every_5_seconds(self):
        _, out = self._spawns()
        bats = [t for t, row in out if row == "Bat"]
        self.assertEqual(len(bats), 6)
        self.assertEqual(bats[0], bats[1])
        self.assertEqual(bats[2] - bats[0], 5000)
        self.assertEqual(bats[4] - bats[2], 5000)

    def test_a_bat_has_81_hp(self):
        b, _ = self._spawns()
        self.assertEqual(bodies(b, 0, "Bat")[0].hp.maximum, 81)

    def test_one_bat_on_death(self):
        """One Bat on death. Settled (troop-mech-c): the audit's "real 2" was a
        2017 note; the current sources all say 1 - the wiki Cards spawner table
        ("2 every 5 seconds and 1 upon death"), the shipped 2026-10 client table
        (darkwitch.toml DeathSpawnCount = 1) and the RoyaleAPI cards_stats row
        (death_spawn_count 1), all in real_game_stats.json / data/tables."""
        b = battle("DarkWitch")
        play(b, 0, "DarkWitch", 9000, 8000)
        for _ in range(30):
            b.step()
        witch = bodies(b, 0, "DarkWitch")[0]
        before = {u.id for u in bodies(b, 0)}
        witch.hp.hit_points = 0
        witch.hp.team_pools = [0, 0]
        for _ in range(10):
            b.step()
        self.assertEqual(len([u for u in bodies(b, 0, "Bat") if u.id not in before]), 1)


class PartyHutTest(unittest.TestCase):

    def _hut(self):
        b = battle("GoblinPartyHut")
        self.assertTrue(play(b, 0, "GoblinPartyHut", 9000, Y0))
        b.step()
        return b, bodies(b, 0, "GoblinPartyHut")[0]

    def test_costs_5(self):
        b, _ = self._hut()
        self.assertEqual(b.sides[0].spent, 5 * 10000)

    def test_hit_speed_0_7_s_air_and_ground(self):
        _, hut = self._hut()
        self.assertEqual(hut.config.hit_speed, 700)
        self.assertTrue(hut.config.attacks_air and hut.config.attacks_ground)

    def test_lifetime_is_20_seconds(self):
        """Party Hut lifetime, real 20 s (wiki page). Was a mismatch (shipped table 30 s);
        fixed 2026-12-01 by generate_card_data.REAL_LIFE_TIME."""
        _, hut = self._hut()
        self.assertEqual(hut.life_time, 20000)

    @real_game_mismatch
    def test_deploy_time_is_3_5_seconds(self):
        """real-game mismatch: Party Hut deploy, real 3.5 s (wiki page) vs engine 1.0 s
        (shipped table; low confidence)."""
        b = battle("GoblinPartyHut")
        play(b, 0, "GoblinPartyHut", 9000, Y0)
        t0 = b.time_ms
        b.step()
        dummy = frozen(b, 1, "Golem", 9000, Y0 + 8000)
        _, shots = record(b, dummy, 100, t0)
        self.assertAlmostEqual(shots[0], 3500 + 350, delta=50)


class PartyRocketTest(unittest.TestCase):

    def test_costs_5(self):
        # Party Rocket is a NotVisible event card: the ladder refuses it since
        # the new-cards hooks (2026-12), so its cost is checked in an event battle.
        b = battle("GoblinPartyRocket", event_cards=True)
        self.assertTrue(play(b, 0, "GoblinPartyRocket", 9000, 22000))
        self.assertEqual(b.sides[0].spent, 5 * 10000)

    def test_affects_a_troop_3_5_tiles_from_the_centre(self):
        """real-game mismatch: Party Rocket radius, real 4 tiles vs engine 0 (the
        GoblinPartyRocket spell row has radius 0)."""
        b = battle("GoblinPartyRocket", "Knight", event_cards=True)
        knight = frozen(b, 1, "Knight", 9000 + 3500, 22000, hp=None)
        play(b, 0, "GoblinPartyRocket", 9000, 22000)
        for _ in range(120):
            b.step()
        self.assertTrue(knight.dead or knight.hp.hit_points < knight.hp.maximum)


class PhoenixTest(unittest.TestCase):

    def _kill(self):
        b = battle("Phoenix")
        play(b, 0, "Phoenix", 9000, Y0)
        for _ in range(30):
            b.step()
        bird = bodies(b, 0, "Phoenix")[0]
        dummy = frozen(b, 1, "Golem", bird.entity.x + 1000, bird.entity.y)
        before = {u.id for u in bodies(b, 0)}
        last = hp_of(dummy)
        bird.hp.hit_points = 0
        bird.hp.team_pools = [0, 0]
        b.attack_timers_held = True
        drops = []
        for _ in range(20):
            b.step()
            if hp_of(dummy) != last:
                drops.append(last - hp_of(dummy))
                last = hp_of(dummy)
        return b, before, drops

    def test_death_deals_163_in_1_5_tiles(self):
        """Phoenix death damage 163 (wiki): the PhoenixFireball DeathSpawnProjectile
        (special_attacks.py)."""
        _, _, drops = self._kill()
        self.assertIn(163, drops)

    def test_leaves_an_egg_that_hatches(self):
        """Phoenix egg that hatches a Phoenix after 3.8 s (wiki): the fireball's impact
        spawn (special_attacks.py)."""
        b, before, _ = self._kill()
        new = [u.row for u in bodies(b, 0) if u.id not in before]
        self.assertIn("PhoenixEgg", new)


class PoisonTest(unittest.TestCase):

    def _cast(self, target_of):
        b = battle("Poison")
        target = target_of(b)
        self.assertTrue(play(b, 0, "Poison", target.entity.x, target.entity.y))
        drops, _ = record(b, target, 220, b.time_ms)
        return drops

    def test_92_per_second_for_8_seconds_on_a_troop(self):
        """real-game mismatch: Poison on a troop, real 8 x 92 = 736 vs engine 8 x 145
        (the Epic buff dps 57 is scaled on the Common curve)."""
        drops = self._cast(lambda b: frozen(b, 1, "Golem", 9000, 22000))
        self.assertEqual(sum(d for _, d in drops), 736)

    def test_lasts_8_seconds(self):
        drops = self._cast(lambda b: frozen(b, 1, "Golem", 9000, 22000))
        self.assertEqual(len(drops), 8)

    def test_crown_tower_takes_21_per_second(self):
        """real-game mismatch: Poison on a crown tower, real 168 total (21/s, Cards
        table; the card page says 22) vs engine 44/s."""
        drops = self._cast(lambda b: tower(b, 1, "left"))
        self.assertEqual(drops[0][1], 21)

    def test_radius_is_3_5_tiles(self):
        # Cast on a tile centre (9500, 22500): the deploy mask snaps a (9000, 22000)
        # cast there, which would put the "outside" Knight inside the zone.
        b = battle("Poison")
        inside = frozen(b, 1, "Knight", 9500 + 3500 + 400, 22500)
        outside = frozen(b, 1, "Knight", 9500 + 3500 + 900, 22500)
        play(b, 0, "Poison", 9500, 22500)
        record(b, inside, 60, b.time_ms)
        self.assertLess(hp_of(inside), BIG_HP)
        self.assertEqual(hp_of(outside), BIG_HP)


class PrinceTest(unittest.TestCase):

    def test_charge_hit_deals_double_damage(self):
        """Prince charge hit 783. Was 1254 (2023 charge damage; shipped DamageSpecial
        fixed it in e9905f7), then an ordinary 391: 6 tiles left ~2.6 tiles of
        run-up and the 2023 ChargeRange 300 needs 3; shipped prince.toml 250 =
        wiki "Charge Range 2.5" (troop-mech-c)."""
        b = battle("Prince")
        play(b, 0, "Prince", 9000, 9000)
        t0 = b.time_ms
        b.step()
        dummy = frozen(b, 1, "Golem", 9000, 9000 + 6000)
        drops, _ = record(b, dummy, 160, t0)
        self.assertTrue(drops)
        self.assertEqual(drops[0][1], 783)

    def test_charges_after_a_run_up(self):
        """The Prince speeds up (Very Fast) once he has run 2.5 tiles."""
        self.assertGreater(walked_tiles_per_second("Prince"), 60 / 50 + 0.3)


class PrincessTest(unittest.TestCase):

    @real_game_mismatch
    def test_splash_radius_is_2_tiles(self):
        """real-game mismatch: Princess splash, real 2 tiles (wiki page) vs engine 2.5
        (shipped table; low confidence, wiki side)."""
        self.assertEqual(measured("Princess")["unit"].area_radius, 2000)


class RageTest(unittest.TestCase):

    def _cast(self, target_of, card1="Golem"):
        b = battle("Rage", card1)
        target = target_of(b)
        self.assertTrue(play(b, 0, "Rage", target.entity.x, target.entity.y))
        drops, _ = record(b, target, 40, b.time_ms)
        return b, drops

    def test_lasts_4_5_seconds(self):
        """real-game mismatch: Rage duration, real 4.5 s vs engine 6.0 s (2023 row)."""
        b, _ = self._cast(lambda b: frozen(b, 1, "Golem", 9000, 22000))
        zone = [z for z in b.zones if z.side == 0][0]
        self.assertEqual(zone.life_ms, 4500)

    def test_boost_is_30_percent(self):
        """real-game mismatch: Rage boost, real +30% vs engine +35% (2023 row)."""
        b, _ = self._cast(lambda b: frozen(b, 1, "Golem", 9000, 22000))
        zone = [z for z in b.zones if z.side == 0][0]
        self.assertAlmostEqual(zone.hit_speed_multiplier, 1.30, places=2)

    def test_radius_is_3_tiles(self):
        b, _ = self._cast(lambda b: frozen(b, 1, "Golem", 9000, 22000))
        zone = [z for z in b.zones if z.side == 0][0]
        self.assertEqual(zone.radius, 3000)

    def test_deals_179_on_cast(self):
        """Rage damage, real 179 on cast: RageDamage lands at base 112 (REAL_GAME_MECHANICS
        S5; was 0, then the shipped 192)."""
        _, drops = self._cast(lambda b: frozen(b, 1, "Golem", 9000, 22000))
        self.assertTrue(drops)
        self.assertEqual(drops[0][1], 179)

    def test_deals_46_to_a_crown_tower(self):
        """Rage crown-tower damage: 45 per the June 2026 notes (Cards table 46); the
        engine lands 45 (a 25% share)."""
        _, drops = self._cast(lambda b: tower(b, 1, "left"))
        self.assertTrue(drops)
        self.assertIn(drops[0][1], (45, 46))


if __name__ == "__main__":
    unittest.main()
