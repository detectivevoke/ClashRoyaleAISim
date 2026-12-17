"""Card audit, slice 6 of 6: the real game against the engine, one fact per test.

Slice: the last 22 of the 132 ladder cards of src/crsim/data/real_game/
real_game_stats.json (event-only cards excluded as in tools/real_stats_check.py
EVENT_ONLY), sorted by display name: Skeletons .. Zappies.

The REAL GAME is the benchmark. Every expected value is
a published real-game number, with its source in the FACTS table:

  CT  wiki "Cards" comparison tables, tournament level 11 (revision 2026-11-29)
  PG  the card's wiki page (infobox / attribute table / level-11 #vardefine)
  VH  wiki "Version History" balance change newer than both (2026-09-08, 2026-10-05)

all retrieved 2026-11-30 into the snapshot above (docs/REAL_GAME_STATS.md). Level-16
values are derived from level 11 with the real rarity multipliers (Common 409/256).

The engine side is measured through the public Battle API: play_card / _spawn,
step, the bodies in battle.units and the hit points they take. Damage and hit
speed are measured on a stationary dummy (an enemy Elixir Collector with its hit
points raised and its decay off) with the crown towers held, so every hit point it
loses is the audited card's. Where the engine disagrees today the test is an
expected failure whose reason names the real and engine values; the suite stays
green and a fix turns the expected failure into an unexpected success.

No engine or data file is changed by this file. Full table: the development notes.
"""

import functools
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle
from crsim.card_data_all import PROJECTILES, SPELLS

CT = "wiki Cards table"
PG = "wiki card page"
VH = "wiki Version History"
DERIVED = "level 11 x 409/256 (real Common multipliers)"

DUMMY = "ElixirCollector"
DUMMY_AT = (9000, 14000)
TICK = 50


def mismatch(reason):
    """An expected failure carrying the real-vs-engine reason."""
    def wrap(func):
        func.mismatch_reason = reason
        return unittest.expectedFailure(func)
    return wrap


# ---------------------------------------------------------------- harness

def _arm(battle, side, card):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


def _hold_towers(battle, sides=(0, 1)):
    """Keeps the crown towers silent: no tower shot ever lands on a dummy."""
    for unit in battle.units:
        if unit.side in sides and unit.kind in ("king", "princess"):
            unit.target.targeting_component_active = False
            unit.hold_fire = True
            unit.activation_delay_ms = -1


def _make_dummy(battle, card=DUMMY, at=DUMMY_AT, side=1):
    battle._spawn(side, card, *at)
    dummy = [u for u in battle.units if u.side == side and u.kind not in ("king", "princess")][-1]
    dummy.hp.hit_points = dummy.hp.maximum = 10 ** 7
    dummy.hp.decay_step = 0
    dummy.decay_step = 0
    dummy.life_time = 0
    return dummy


def _new_bodies(battle, before):
    return [u for u in battle.units if u.id not in before and u.side == 0]


@functools.lru_cache(maxsize=None)
def played(card, level=11):
    """Plays a card for side 0 on its own half; returns (battle, first-tick bodies)."""
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8), levels=(level, 11))
    _hold_towers(battle)
    before = {u.id for u in battle.units}
    _arm(battle, 0, card)
    ok = battle.play_card(0, card, 9000, 9000)
    if not ok:
        return battle, []
    battle.step()
    return battle, _new_bodies(battle, before)


def bodies(card, row=None, level=11):
    _, units = played(card, level)
    return [u for u in units if row is None or u.card == row]


def first_body(card, row=None, level=11):
    units = bodies(card, row, level)
    return units[0] if units else None


def hp(card, row=None, level=11):
    unit = first_body(card, row, level)
    return unit.hp.maximum if unit is not None and unit.hp is not None else None


def count(card, row):
    return len(bodies(card, row))


def cost(card):
    return Battle(decks=((card,) * 8, ("Knight",) * 8))._cost(card)


def deploy_ms(card):
    """Milliseconds from play_card until the first body leaves DEPLOYING."""
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
    _hold_towers(battle)
    before = {u.id for u in battle.units}
    _arm(battle, 0, card)
    if not battle.play_card(0, card, 9000, 9000):
        return None
    start = battle.time_ms
    unit = None
    while battle.time_ms - start < 10000:
        battle.step()
        if unit is None:
            new = _new_bodies(battle, before)
            unit = new[0] if new else None
        if unit is not None and unit.entity.state != S.DEPLOYING:
            return battle.time_ms - start
    return None


@functools.lru_cache(maxsize=None)
def dummy_hits(row, dist=3000, ticks=240, side_card=None, dummy=DUMMY):
    """One body of `row` against the stationary dummy: [(ms after spawn, hp lost)]."""
    battle = Battle(decks=((side_card or "Knight",) * 8, ("Knight",) * 8))
    _hold_towers(battle)
    target = _make_dummy(battle, dummy)
    for _ in range(5):
        battle.step()
    battle._spawn(0, row, DUMMY_AT[0], DUMMY_AT[1] - dist)
    attacker = [u for u in battle.units if u.side == 0 and u.card == row][0]
    attacker.spawn_count = 0  # a Witch's skeletons would hit the dummy too
    start = battle.time_ms
    events, last = [], target.hp.hit_points
    for _ in range(ticks):
        battle.step()
        if target.hp.hit_points != last:
            events.append((battle.time_ms - start, last - target.hp.hit_points))
            last = target.hp.hit_points
    return tuple(events)


def damage(row, **kw):
    events = dummy_hits(row, **kw)
    return events[0][1] if events else None


def hit_speed(row, **kw):
    events = dummy_hits(row, **kw)
    if len(events) < 3:
        return None
    return events[2][0] - events[1][0]


def first_hit(unit):
    """The engine row's first hit, hit speed less load time (the wiki's convention)."""
    if unit is None:
        return None
    return unit.config.hit_speed - unit.config.load_time


def targets(unit):
    if unit is None:
        return None
    if unit.config.target_only_buildings:
        return "Buildings"
    if unit.config.attacks_air and unit.config.attacks_ground:
        return "Air & Ground"
    return "Ground" if unit.config.attacks_ground else "Air"


def area_radius(unit):
    if unit is None:
        return None
    if unit.area_radius:
        return unit.area_radius
    row = PROJECTILES.get(unit.projectile or "", {})
    return row.get("radius", 0) or 0


def projectile_speed(unit):
    if unit is None or not unit.projectile:
        return None
    return PROJECTILES.get(unit.projectile, {}).get("speed")


@functools.lru_cache(maxsize=None)
def walk_tiles_per_s(card, ticks=40):
    """Tiles per second walked in the open on the left lane, after deploying."""
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
    _hold_towers(battle)
    _arm(battle, 0, card)
    battle.play_card(0, card, 3500, 9000)
    battle.step()
    unit = [u for u in battle.units if u.side == 0 and u.kind == "troop"][0]
    unit.spawn_count = 0
    while unit.entity.state != S.MOVING and battle.time_ms < 5000:
        battle.step()
    for _ in range(5):
        battle.step()
    x0, y0 = unit.entity.x, unit.entity.y
    for _ in range(ticks):
        battle.step()
    moved = ((unit.entity.x - x0) ** 2 + (unit.entity.y - y0) ** 2) ** 0.5
    return moved / 1000.0 / (ticks * TICK / 1000.0)


@functools.lru_cache(maxsize=None)
def spell_hits(card, at, dummy="Golem", dummy_at=(9000, 20000), ticks=80):
    """Casts `card` for side 0 at `at`; returns (played, dummy events, left princess events, dummy)."""
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
    _hold_towers(battle)
    target = _make_dummy(battle, dummy, dummy_at)
    for _ in range(5):
        battle.step()
    tower = [u for u in battle.units if u.side == 1 and u.kind == "princess" and u.slot == "left"][0]
    _arm(battle, 0, card)
    ok = battle.play_card(0, card, *at)
    start = battle.time_ms
    events, tower_events = [], []
    last, tower_last = target.hp.hit_points, tower.hp.hit_points
    stun_seen = 0
    for _ in range(ticks):
        battle.step()
        if target.hp.hit_points != last:
            events.append((battle.time_ms - start, last - target.hp.hit_points))
            last = target.hp.hit_points
        if tower.hp.hit_points != tower_last:
            tower_events.append((battle.time_ms - start, tower_last - tower.hp.hit_points))
            tower_last = tower.hp.hit_points
        stun_seen = max(stun_seen, target.stun_until_ms - start)
    return ok, tuple(events), tuple(tower_events), stun_seen


def spell_damage(card):
    _, events, _, _ = spell_hits(card, (9000, 20000))
    return events[0][1] if events else None


def spell_crown_damage(card):
    _, _, tower_events, _ = spell_hits(card, (3500, 25500))
    return tower_events[0][1] if tower_events else None


def spell_row(card, column):
    row = SPELLS.get(card)
    return None if row is None else row.get(column)


def spell_has_effect(card):
    """True when casting the card damages a Golem standing on the cast point."""
    ok, events, _, _ = spell_hits(card, (9000, 20000), ticks=120)
    return bool(ok and events)


def level16(value):
    return value * 409 // 256


# ---------------------------------------------------------------- tests

class _Audit(unittest.TestCase):
    def near(self, engine, real, tol):
        self.assertIsNotNone(engine, "engine value missing")
        self.assertLessEqual(abs(engine - real), tol, "engine %r vs real %r" % (engine, real))


class SkeletonsAudit(_Audit):
    def test_cost_1(self):
        self.assertEqual(cost("Skeletons"), 1)  # CT

    def test_count_3(self):
        self.assertEqual(count("Skeletons", "Skeleton"), 3)  # CT

    def test_hp_81(self):
        self.assertEqual(hp("Skeletons"), 81)  # CT

    def test_hp_level16(self):
        self.near(hp("Skeletons", level=16), level16(81), 1)  # DERIVED

    def test_damage_81(self):
        self.assertEqual(damage("Skeleton"), 81)  # CT

    def test_hit_speed_1100(self):
        self.assertEqual(hit_speed("Skeleton"), 1100)

    def test_first_hit_500(self):
        self.assertEqual(first_hit(first_body("Skeletons")), 500)  # PG

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("Skeletons"), 1000)  # PG

    def test_range_500(self):
        self.assertEqual(first_body("Skeletons").config.range, 500)  # PG Melee: Short (0.5)

    def test_targets_ground(self):
        self.assertEqual(targets(first_body("Skeletons")), "Ground")  # PG

    def test_speed_tier_fast_90(self):
        self.assertEqual(first_body("Skeletons").speed_config.speed, 90)  # PG

    def test_summon_radius_500(self):
        # Settled 2026-12-01 (heal-spirit), wiki-side: was a mismatch for 530 (VH
        # 2026-10-05). The live 16.635.8 data (2026-11-03, after the 2026-10-05
        # change and its 2026-10-19 follow-up) and its tick-exact recordings place
        # the Skeletons on radius 500; docs/REAL_GAME_STATS.md "Skeletons summon
        # radius: decision".
        # The three skeletons stand on a triangle whose side is twice the summon
        # radius (corners 578 = 500 * 2 / sqrt(3) from the centre).
        units = bodies("Skeletons", "Skeleton")
        cx = sum(u.entity.x for u in units) / 3.0
        cy = sum(u.entity.y for u in units) / 3.0
        ring = max(((u.entity.x - cx) ** 2 + (u.entity.y - cy) ** 2) ** 0.5 for u in units)
        self.near(ring * 3 ** 0.5 / 2, 500, 5)


class SparkyAudit(_Audit):
    def test_cost_6(self):
        self.assertEqual(cost("ZapMachine"), 6)  # CT

    def test_count_1(self):
        self.assertEqual(count("ZapMachine", "ZapMachine"), 1)  # CT

    def test_hp_1451(self):
        self.assertEqual(hp("ZapMachine"), 1451)  # CT

    def test_hp_level16(self):
        self.near(hp("ZapMachine", level=16), level16(1451), 9)  # DERIVED (0.6%)

    def test_damage_1331(self):
        self.assertEqual(damage("ZapMachine"), 1331)  # CT

    def test_hit_speed_4000(self):
        self.assertEqual(hit_speed("ZapMachine", ticks=300), 4000)  # CT

    def test_first_hit_1000(self):
        self.assertEqual(first_hit(first_body("ZapMachine")), 1000)  # PG

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("ZapMachine"), 1000)  # PG

    def test_range_5000(self):
        self.assertEqual(first_body("ZapMachine").config.range, 5000)  # PG

    def test_targets_ground(self):
        self.assertEqual(targets(first_body("ZapMachine")), "Ground")  # PG

    def test_speed_tier_slow_45(self):
        self.assertEqual(first_body("ZapMachine").speed_config.speed, 45)  # PG

    def test_splash_radius_1800(self):
        self.assertEqual(area_radius(first_body("ZapMachine")), 1800)  # PG

    def test_projectile_speed_1400(self):
        self.assertEqual(projectile_speed(first_body("ZapMachine")), 1400)  # PG

    def test_stun_resets_the_charge(self):
        """PG: a stun (Zap) resets Sparky's charge; the shot comes a full first hit after the stun."""
        battle = Battle(decks=(("ZapMachine",) * 8, ("Zap",) * 8))
        _hold_towers(battle)
        target = _make_dummy(battle)
        battle._spawn(0, "ZapMachine", DUMMY_AT[0], DUMMY_AT[1] - 3000)
        sparky = [u for u in battle.units if u.card == "ZapMachine"][0]
        start = battle.time_ms
        # Unstunned, the first shot lands at 2050 ms (1000 deploy + 1000 charge + flight).
        while battle.time_ms - start < 1800:
            battle.step()
        _arm(battle, 1, "Zap")
        self.assertTrue(battle.play_card(1, "Zap", sparky.entity.x, sparky.entity.y))
        last, first = target.hp.hit_points, None
        while battle.time_ms - start < 9000 and first is None:
            battle.step()
            if target.hp.hit_points != last:
                first = battle.time_ms - start
        stun_end = sparky.stun_until_ms - start
        self.assertIsNotNone(first)
        # The stun ends at ~2300 ms. A reset charge reloads (3000 ms load) before the
        # shot, so the shot lands no sooner than the stun's end plus the load; the
        # engine fires at stun end + 4000 (load + the 1000 ms first hit).
        self.assertGreaterEqual(first, stun_end + 3000)


class SpearGoblinsAudit(_Audit):
    def test_cost_2(self):
        self.assertEqual(cost("SpearGoblins"), 2)

    def test_count_3(self):
        self.assertEqual(count("SpearGoblins", "SpearGoblin"), 3)

    def test_hp_133(self):
        self.assertEqual(hp("SpearGoblins"), 133)

    def test_hp_level16(self):
        self.near(hp("SpearGoblins", level=16), level16(133), 1)

    def test_damage_81(self):
        self.assertEqual(damage("SpearGoblin"), 81)

    def test_hit_speed_1600(self):
        self.assertEqual(hit_speed("SpearGoblin"), 1600)

    def test_first_hit_500(self):
        self.assertEqual(first_hit(first_body("SpearGoblins")), 500)

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("SpearGoblins"), 1000)

    def test_range_5000(self):
        self.assertEqual(first_body("SpearGoblins").config.range, 5000)

    def test_targets_air_and_ground(self):
        self.assertEqual(targets(first_body("SpearGoblins")), "Air & Ground")

    def test_speed_tier_very_fast_120(self):
        self.assertEqual(first_body("SpearGoblins").speed_config.speed, 120)

    def test_projectile_speed_500(self):
        self.assertEqual(projectile_speed(first_body("SpearGoblins")), 500)


class SpiritEmpressAudit(_Audit):
    """A Legendary troop in the ladder pool: 3 elixir ground form, 6 elixir air form."""

    def test_play_makes_a_body(self):
        self.assertGreaterEqual(len(bodies("MergeMaiden")), 1)

    def test_cost_6(self):
        self.assertEqual(cost("MergeMaiden"), 6)  # CT (air form)

    def _form(self, row):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle._spawn(0, row, 9000, 9000)
        return [u for u in battle.units if u.card == row][0]

    def test_air_form_hp_1121(self):
        self.assertEqual(self._form("MergeMaiden_Mounted").hp.maximum, 1121)  # CT

    def test_air_form_damage_320(self):
        self.assertEqual(damage("MergeMaiden_Mounted"), 320)  # CT

    def test_air_form_hit_speed_1400(self):
        self.assertEqual(hit_speed("MergeMaiden_Mounted"), 1400)  # CT

    def test_air_form_is_air_range_5000(self):
        unit = self._form("MergeMaiden_Mounted")
        self.assertTrue(unit.entity.air)  # PG Transport: Air
        self.assertEqual(unit.config.range, 5000)
        self.assertEqual(targets(unit), "Air & Ground")
        self.assertEqual(unit.speed_config.speed, 60)

    @mismatch("real-game mismatch: Spirit Empress air form first hit, real 600 ms (PG, low confidence) "
              "vs engine 500 ms (hit 1400 - load 900)")
    def test_air_form_first_hit_600(self):
        self.assertEqual(first_hit(self._form("MergeMaiden_Mounted")), 600)

    def test_ground_form_columns(self):
        unit = self._form("MergeMaiden_Normal")
        self.assertFalse(unit.entity.air)
        self.assertEqual(unit.config.range, 1200)  # PG Melee: Medium (1.2)
        self.assertEqual(unit.config.hit_speed, 1200)  # PG
        self.assertEqual(targets(unit), "Ground")
        self.assertEqual(unit.speed_config.speed, 90)  # PG Fast

    @mismatch("real-game mismatch: Spirit Empress ground form first hit, real 300 ms (PG, low "
              "confidence) vs engine 400 ms (hit 1200 - load 800)")
    def test_ground_form_first_hit_300(self):
        self.assertEqual(first_hit(self._form("MergeMaiden_Normal")), 300)


class SuspiciousBushAudit(_Audit):
    def test_cost_2(self):
        self.assertEqual(cost("SuspiciousBush"), 2)

    def test_bush_hp_81(self):
        self.assertEqual(hp("SuspiciousBush"), 81)  # CT

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("SuspiciousBush"), 1000)

    def test_speed_tier_medium_60(self):
        self.assertEqual(first_body("SuspiciousBush").speed_config.speed, 60)

    # Fixed: the row now carries TargetOnlyBuildings (suspicious_bush.toml).
    def test_targets_buildings(self):
        self.assertEqual(targets(first_body("SuspiciousBush")), "Buildings")

    def test_releases_two_bush_goblins_on_death(self):
        battle = Battle(decks=(("SuspiciousBush",) * 8, ("Zap",) * 8))
        _hold_towers(battle)
        _arm(battle, 0, "SuspiciousBush")
        battle.play_card(0, "SuspiciousBush", 9000, 9000)
        for _ in range(30):
            battle.step()
        bush = [u for u in battle.units if u.card == "SuspiciousBush"][0]
        _arm(battle, 1, "Zap")
        battle.play_card(1, "Zap", bush.entity.x, bush.entity.y)
        for _ in range(30):
            battle.step()
        self.assertEqual(len([u for u in battle.units if u.card == "BushGoblin" and u.side == 0]), 2)

    def test_bush_goblin_columns(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle._spawn(0, "BushGoblin", 9000, 9000)
        goblin = [u for u in battle.units if u.card == "BushGoblin"][0]
        self.assertEqual(goblin.hp.maximum, 337)  # CT Bush Goblins
        self.assertEqual(goblin.config.range, 800)  # PG Melee: Short (0.8)
        self.assertEqual(targets(goblin), "Ground")
        self.assertEqual(goblin.speed_config.speed, 60)

    def test_bush_goblin_damage_256(self):
        self.assertEqual(damage("BushGoblin"), 256)  # CT

    def test_bush_goblin_hit_speed_1400(self):
        self.assertEqual(hit_speed("BushGoblin"), 1400)  # CT


class TeslaAudit(_Audit):
    def test_cost_4(self):
        self.assertEqual(cost("Tesla"), 4)

    def test_hp_1182(self):
        self.assertEqual(hp("Tesla"), 1182)  # CT (page #vardefine says 1152)

    def test_hp_level16(self):
        self.near(hp("Tesla", level=16), level16(1182), 8)

    def test_damage_220(self):
        self.assertEqual(damage("Tesla"), 220)

    def test_hit_speed_1100(self):
        self.assertEqual(hit_speed("Tesla"), 1100)

    @mismatch("real-game mismatch: Tesla first hit, real 500 ms (PG) vs engine 400 ms (hit 1100 - "
              "load 700, equals the shipped table; low confidence, wiki convention)")
    def test_first_hit_500(self):
        self.assertEqual(first_hit(first_body("Tesla")), 500)

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("Tesla"), 1000)

    def test_range_5500(self):
        self.assertEqual(first_body("Tesla").config.range, 5500)

    def test_targets_air_and_ground(self):
        self.assertEqual(targets(first_body("Tesla")), "Air & Ground")

    def test_lifetime_25000(self):
        self.assertEqual(first_body("Tesla").life_time, 25000)

    def test_hides_when_idle(self):
        battle, units = played("Tesla")
        tesla = units[0]
        for _ in range(60):
            battle.step()
        self.assertGreater(tesla.view.hidden_countdown_ms, 0)


class TheLogAudit(_Audit):
    def test_cost_2(self):
        self.assertEqual(cost("Log"), 2)

    def test_damage_268(self):
        self.assertEqual(spell_damage("Log"), 268)

    def test_crown_tower_damage_35(self):
        self.assertEqual(spell_crown_damage("Log"), 35)

    def test_range_10100(self):
        self.assertEqual(spell_row("Log", "range"), 10100)  # PG 10.1 tiles

    def test_width_3900(self):
        self.assertEqual(2 * spell_row("Log", "radius"), 3900)  # PG width 3.9 tiles

    def test_ground_only(self):
        """PG Target: Ground. A Minion standing on the Log's path is not hit."""
        _, events, _, _ = spell_hits("Log", (9000, 20000), dummy="Minions", dummy_at=(9000, 21000))
        self.assertEqual(events, ())


class ThreeMusketeersAudit(_Audit):
    def test_cost_9(self):
        self.assertEqual(cost("ThreeMusketeers"), 9)

    # The card now plays the reworked row (ThreeMusketeer_Rework, generate_card_data's
    # Three Musketeers block); the measured row names follow it.
    def test_count_3(self):
        # The card plays the reworked row since 2026-12 (VH 2026-10-05).
        self.assertEqual(count("ThreeMusketeers", "ThreeMusketeer_Rework"), 3)

    def test_hp_906(self):
        self.assertEqual(hp("ThreeMusketeers"), 906)

    def test_hp_level16(self):
        self.near(hp("ThreeMusketeers", level=16), level16(906), 9)

    def test_ranged_damage_204(self):
        # From 5 tiles: at 3 the 1000-radius dummy is inside the bayonet's
        # 1600 reach beyond both radii.
        self.assertEqual(damage("ThreeMusketeer_Rework", dist=5000), 204)

    def test_hit_speed_1300(self):
        self.assertEqual(hit_speed("ThreeMusketeer_Rework"), 1300)

    @mismatch("real-game mismatch: Three Musketeers first hit, real 700 ms (PG) vs engine 800 ms")
    def test_first_hit_700(self):
        self.assertEqual(first_hit(first_body("ThreeMusketeers")), 700)

    def test_melee_damage_314(self):
        self.assertEqual(damage("ThreeMusketeer_Rework", dist=1400), 314)

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("ThreeMusketeers"), 1000)

    def test_range_6000(self):
        self.assertEqual(first_body("ThreeMusketeers").config.range, 6000)

    def test_targets_air_and_ground(self):
        self.assertEqual(targets(first_body("ThreeMusketeers")), "Air & Ground")

    def test_speed_tier_medium_60(self):
        self.assertEqual(first_body("ThreeMusketeers").speed_config.speed, 60)


class TombstoneAudit(_Audit):
    def test_cost_3(self):
        self.assertEqual(cost("Tombstone"), 3)

    def test_hp_529(self):
        self.assertEqual(hp("Tombstone"), 529)

    def test_hp_level16(self):
        self.near(hp("Tombstone"), 529, 0)
        self.near(hp("Tombstone", level=16), level16(529), 4)

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("Tombstone"), 1000)

    def test_lifetime_30000(self):
        self.assertEqual(first_body("Tombstone").life_time, 30000)

    def _skeletons_over(self, ms, kill=False):
        battle = Battle(decks=(("Tombstone",) * 8, ("Knight",) * 8))
        _hold_towers(battle)
        _arm(battle, 0, "Tombstone")
        battle.play_card(0, "Tombstone", 9000, 9000)
        battle.step()
        tomb = [u for u in battle.units if u.card == "Tombstone"][0]
        start = battle.time_ms
        while battle.time_ms - start < ms:
            battle.step()
        alive = len([u for u in battle.units if u.card == "Skeleton"])
        if kill:
            tomb.hp.hit_points = 1
            tomb.hp.decay_step = 0
            battle._spawn(1, "Knight", tomb.entity.x, tomb.entity.y + 1500)
            before = alive
            for _ in range(80):
                battle.step()
                if tomb.dead or tomb.removed:
                    break
            ids = {u.id for u in battle.units}
            for _ in range(2):
                battle.step()
            return before, len([u for u in battle.units if u.card == "Skeleton" and u.side == 0
                                and u.id not in ids])
        return alive

    def test_spawns_two_skeletons_every_4_seconds(self):
        # CT: "2 Every 4 seconds"; PG Spawn Speed 4 sec. Two waves inside 8.6 s of life.
        self.assertEqual(self._skeletons_over(8600), 4)

    def test_four_skeletons_on_death(self):
        _, born_at_death = self._skeletons_over(300, kill=True)  # CT: "4 upon death"
        self.assertEqual(born_at_death, 4)


class TornadoAudit(_Audit):
    def test_cost_3(self):
        self.assertEqual(cost("Tornado"), 3)

    def test_damage_84(self):
        self.assertEqual(spell_damage("Tornado"), 84)

    def test_crown_tower_damage_25(self):
        self.assertEqual(spell_crown_damage("Tornado"), 25)

    def test_duration_1050(self):
        self.assertEqual(spell_row("Tornado", "life_duration"), 1050)  # PG 1.05 s

    def test_radius_5500(self):
        self.assertEqual(spell_row("Tornado", "radius"), 5500)  # PG 5.5 tiles

    def test_hits_air_and_ground(self):
        self.assertTrue(spell_row("Tornado", "hits_air") and spell_row("Tornado", "hits_ground"))

    def test_pulls_toward_the_centre(self):
        """PG: Tornado drags troops toward its centre. A Knight 3 tiles off-centre ends nearer."""
        battle = Battle(decks=(("Tornado",) * 8, ("Knight",) * 8))
        _hold_towers(battle)
        knight = _make_dummy(battle, "Knight", (12000, 20000))
        battle.step()
        _arm(battle, 0, "Tornado")
        self.assertTrue(battle.play_card(0, "Tornado", 9000, 20000))
        x0 = knight.entity.x
        for _ in range(22):
            battle.step()
        self.assertLess(knight.entity.x, x0 - 1000)


class TowerPrincessAudit(_Audit):
    def _shots(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        _hold_towers(battle, sides=(1,))
        for unit in battle.units:
            if unit.kind == "king":
                unit.target.targeting_component_active = False
                unit.hold_fire = True
                unit.activation_delay_ms = -1
        target = _make_dummy(battle, DUMMY, (3500, 12500))
        start, last, events = battle.time_ms, target.hp.hit_points, []
        for _ in range(80):
            battle.step()
            if target.hp.hit_points != last:
                events.append((battle.time_ms - start, last - target.hp.hit_points))
                last = target.hp.hit_points
        return events

    def test_hp_3052(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        tower = [u for u in battle.units if u.kind == "princess"][0]
        self.assertEqual(tower.hp.maximum, 3052)  # CT

    def test_damage_109(self):
        self.assertEqual(self._shots()[0][1], 109)  # CT

    def test_hit_speed_800(self):
        events = self._shots()
        self.assertEqual(events[2][0] - events[1][0], 800)  # CT

    def test_range_7500(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        tower = [u for u in battle.units if u.kind == "princess"][0]
        self.assertEqual(tower.config.range, 7500)  # PG
        self.assertEqual(targets(tower), "Air & Ground")


class ValkyrieAudit(_Audit):
    def test_cost_4(self):
        self.assertEqual(cost("Valkyrie"), 4)

    def test_hp_1907(self):
        self.assertEqual(hp("Valkyrie"), 1907)

    def test_hp_level16(self):
        self.near(hp("Valkyrie", level=16), level16(1907), 12)

    def test_damage_266(self):
        self.assertEqual(damage("Valkyrie"), 266)

    def test_hit_speed_1500(self):
        self.assertEqual(hit_speed("Valkyrie"), 1500)

    def test_first_hit_100(self):
        self.assertEqual(first_hit(first_body("Valkyrie")), 100)  # PG

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("Valkyrie"), 1000)

    def test_range_1200(self):
        self.assertEqual(first_body("Valkyrie").config.range, 1200)

    def test_targets_ground(self):
        self.assertEqual(targets(first_body("Valkyrie")), "Ground")

    def test_speed_tier_medium_60(self):
        self.assertEqual(first_body("Valkyrie").speed_config.speed, 60)

    def test_splash_radius_2000(self):
        self.assertEqual(area_radius(first_body("Valkyrie")), 2000)

    def test_spin_hits_all_around(self):
        """PG: Valkyrie's splash is a 360-degree spin; a unit behind her is hit with the target."""
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        _hold_towers(battle)
        front = _make_dummy(battle, DUMMY, (9000, 12000))
        behind = _make_dummy(battle, "Golem", (9000, 9600))
        behind.entity.movement_active = False
        battle._spawn(0, "Valkyrie", 9000, 10800)
        f0, b0 = front.hp.hit_points, behind.hp.hit_points
        for _ in range(60):
            battle.step()
        self.assertGreater(f0 - front.hp.hit_points, 0)
        self.assertGreater(b0 - behind.hp.hit_points, 0)


class VinesAudit(_Audit):
    def test_cost_3(self):
        self.assertEqual(cost("Vines"), 3)

    def test_playable_and_damages(self):
        self.assertTrue(spell_has_effect("Vines"))


class VoidAudit(_Audit):
    def test_cost_5(self):
        self.assertEqual(cost("DarkMagic"), 5)

    def test_damages_a_lone_target(self):
        self.assertTrue(spell_has_effect("DarkMagic"))


class WallBreakersAudit(_Audit):
    def test_cost_2(self):
        self.assertEqual(cost("Wallbreakers"), 2)

    def test_count_2(self):
        self.assertEqual(count("Wallbreakers", "Wallbreaker"), 2)

    def test_hp_330(self):
        self.assertEqual(hp("Wallbreakers"), 330)

    def test_hp_level16(self):
        self.near(hp("Wallbreakers", level=16), level16(330), 2)

    def test_damage_302(self):
        self.assertEqual(damage("Wallbreaker"), 302)  # VH 2026-10-05

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("Wallbreakers"), 1000)

    def test_range_500(self):
        self.assertEqual(first_body("Wallbreakers").config.range, 500)

    def test_targets_buildings(self):
        self.assertEqual(targets(first_body("Wallbreakers")), "Buildings")

    def test_speed_tier_very_fast_120(self):
        self.assertEqual(first_body("Wallbreakers").speed_config.speed, 120)

    def test_splash_radius_1500(self):
        self.assertEqual(area_radius(first_body("Wallbreakers")), 1500)

    def test_kamikaze_one_hit(self):
        """PG: a Wall Breaker dies in its own blast: one hit per body, then gone."""
        events = dummy_hits("Wallbreaker")
        self.assertEqual(len(events), 1)


class WarmthAudit(_Audit):
    def test_cost_1(self):
        self.assertEqual(cost("WarmSpell"), 1)  # PG

    def test_has_a_spell_row(self):
        self.assertIsNotNone(SPELLS.get("WarmSpell"))


class WitchAudit(_Audit):
    def test_cost_5(self):
        self.assertEqual(cost("Witch"), 5)

    def test_hp_839(self):
        self.assertEqual(hp("Witch"), 839)

    def test_hp_level16(self):
        self.near(hp("Witch", level=16), level16(839), 6)

    def test_damage_135(self):
        self.assertEqual(damage("Witch"), 135)

    def test_hit_speed_1100(self):
        self.assertEqual(hit_speed("Witch"), 1100)

    def test_first_hit_700(self):
        self.assertEqual(first_hit(first_body("Witch")), 700)

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("Witch"), 1000)

    def test_range_5500(self):
        self.assertEqual(first_body("Witch").config.range, 5500)

    def test_targets_air_and_ground(self):
        self.assertEqual(targets(first_body("Witch")), "Air & Ground")

    def test_speed_tier_medium_60(self):
        self.assertEqual(first_body("Witch").speed_config.speed, 60)

    def test_splash_radius_1500(self):
        self.assertEqual(area_radius(first_body("Witch")), 1500)

    def test_projectile_speed_600(self):
        self.assertEqual(projectile_speed(first_body("Witch")), 600)

    def test_spawns_four_skeletons_every_7_seconds(self):
        """CT: '4 Every 7 seconds'. Two waves of four, 7 s apart, in the first 9.5 s."""
        battle = Battle(decks=(("Witch",) * 8, ("Knight",) * 8))
        _hold_towers(battle)
        _arm(battle, 0, "Witch")
        battle.play_card(0, "Witch", 9000, 6000)
        seen, times = set(), []
        for _ in range(190):
            battle.step()
            for unit in battle.units:
                if unit.card == "Skeleton" and unit.id not in seen:
                    seen.add(unit.id)
                    times.append(battle.time_ms)
        waves = sorted(set(times))
        self.assertEqual(len(times), 8)
        self.assertEqual(len(waves), 2)
        self.assertEqual(waves[1] - waves[0], 7000)


class WizardAudit(_Audit):
    def test_cost_5(self):
        self.assertEqual(cost("Wizard"), 5)

    def test_hp_755(self):
        self.assertEqual(hp("Wizard"), 755)  # CT (page #vardefine 832 is older)

    def test_hp_level16(self):
        self.near(hp("Wizard", level=16), level16(755), 5)

    def test_damage_304(self):
        self.assertEqual(damage("Wizard"), 304)  # CT

    def test_hit_speed_1400(self):
        self.assertEqual(hit_speed("Wizard"), 1400)

    def test_first_hit_500(self):
        self.assertEqual(first_hit(first_body("Wizard")), 500)  # VH 2026-09-08

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("Wizard"), 1000)

    def test_range_5500(self):
        self.assertEqual(first_body("Wizard").config.range, 5500)

    def test_targets_air_and_ground(self):
        self.assertEqual(targets(first_body("Wizard")), "Air & Ground")

    def test_speed_tier_medium_60(self):
        self.assertEqual(first_body("Wizard").speed_config.speed, 60)

    def test_splash_radius_1500(self):
        self.assertEqual(area_radius(first_body("Wizard")), 1500)

    def test_projectile_speed_600(self):
        self.assertEqual(projectile_speed(first_body("Wizard")), 600)


class WizardTrioAudit(_Audit):
    def test_cost_7(self):
        self.assertEqual(cost("TriWizards"), 7)  # PG

    @mismatch("real-game mismatch: Wizard Trio is a 7-elixir ladder card (PG), engine refuses "
              "'TriWizards' on the ladder (NotVisible in 16.635.8; card_effects event-only)")
    def test_play_makes_bodies(self):
        self.assertGreaterEqual(len(bodies("TriWizards")), 1)


class XBowAudit(_Audit):
    def test_cost_6(self):
        self.assertEqual(cost("Xbow"), 6)

    def test_hp_1600(self):
        self.assertEqual(hp("Xbow"), 1600)

    def test_hp_level16(self):
        self.near(hp("Xbow", level=16), level16(1600), 10)

    def test_damage_61(self):
        self.assertEqual(damage("Xbow"), 61)  # VH 2026-10-05

    def test_hit_speed_400(self):
        self.assertEqual(hit_speed("Xbow"), 400)

    def test_first_hit_400(self):
        self.assertEqual(first_hit(first_body("Xbow")), 400)

    def test_deploy_3500(self):
        self.assertEqual(deploy_ms("Xbow"), 3500)  # PG 3.5 s

    def test_range_11500(self):
        self.assertEqual(first_body("Xbow").config.range, 11500)

    def test_targets_ground(self):
        self.assertEqual(targets(first_body("Xbow")), "Ground")

    def test_lifetime_30000(self):
        self.assertEqual(first_body("Xbow").life_time, 30000)


class ZapAudit(_Audit):
    def test_cost_2(self):
        self.assertEqual(cost("Zap"), 2)

    def test_damage_192(self):
        self.assertEqual(spell_damage("Zap"), 192)

    def test_crown_tower_damage_48(self):
        self.assertEqual(spell_crown_damage("Zap"), 48)

    def test_radius_2500(self):
        self.assertEqual(spell_row("Zap", "radius"), 2500)

    def test_stun_500(self):
        _, events, _, stun = spell_hits("Zap", (9000, 20000))
        self.near(stun - events[0][0], 500, TICK)  # PG Stun Duration 0.5 s

    def test_hits_air_and_ground(self):
        self.assertTrue(spell_row("Zap", "hits_air") and spell_row("Zap", "hits_ground"))


class ZappiesAudit(_Audit):
    def test_cost_4(self):
        self.assertEqual(cost("MiniSparkys"), 4)

    def test_count_3(self):
        self.assertEqual(count("MiniSparkys", "MiniZapMachine"), 3)

    def test_hp_529(self):
        self.assertEqual(hp("MiniSparkys"), 529)

    def test_hp_level16(self):
        self.near(hp("MiniSparkys", level=16), level16(529), 4)

    def test_damage_117(self):
        self.assertEqual(damage("MiniZapMachine"), 117)

    def test_hit_speed_2300(self):
        self.assertEqual(hit_speed("MiniZapMachine"), 2300)  # VH 2026-09-08

    def test_first_hit_800(self):
        self.assertEqual(first_hit(first_body("MiniSparkys")), 800)

    def test_deploy_1000(self):
        self.assertEqual(deploy_ms("MiniSparkys"), 1000)

    def test_range_4500(self):
        self.assertEqual(first_body("MiniSparkys").config.range, 4500)

    def test_targets_air_and_ground(self):
        self.assertEqual(targets(first_body("MiniSparkys")), "Air & Ground")

    def test_speed_tier_medium_60(self):
        self.assertEqual(first_body("MiniSparkys").speed_config.speed, 60)

    def test_stun_500_on_hit(self):
        """PG Stun Duration 0.5 s: each Zappy hit stuns its target for half a second."""
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        _hold_towers(battle)
        target = _make_dummy(battle, "Golem", DUMMY_AT)
        target.entity.movement_active = False
        battle._spawn(0, "MiniZapMachine", DUMMY_AT[0], DUMMY_AT[1] - 3000)
        last, hit_at = target.hp.hit_points, None
        while battle.time_ms < 6000 and hit_at is None:
            battle.step()
            if target.hp.hit_points != last:
                hit_at = battle.time_ms
        self.assertIsNotNone(hit_at)
        self.near(target.stun_until_ms - hit_at, 500, TICK)


class MovementSpeedAudit(_Audit):
    """Tiles per second walked in the open. The tier is game units per 50 ms tick
    (Medium 60 = 1.2 tiles/s in the real game; docs/SPEED_UNIT.md)."""

    TIERS = {"Skeletons": 90, "ZapMachine": 45, "SpearGoblins": 120, "SuspiciousBush": 60,
             "ThreeMusketeers": 60, "Valkyrie": 60, "Wallbreakers": 120, "Witch": 60,
             "Wizard": 60, "MiniSparkys": 60}

    def test_tiers_are_proportional(self):
        """Every card walks at its tier relative to the Valkyrie (Medium, 60), within 6%."""
        reference = walk_tiles_per_s("Valkyrie")
        for card, tier in self.TIERS.items():
            with self.subTest(card=card):
                ratio = walk_tiles_per_s(card) / reference
                self.assertAlmostEqual(ratio, tier / 60.0, delta=0.06 * tier / 60.0)

    def test_medium_is_1_2_tiles_per_second(self):
        # Was an expected failure against "60 tiles/minute = 1.0 tile/s". That reading is
        # unsourced and refuted: the game's recorded traces move a speed-60 row 60 units
        # per 50 ms frame = 1.2 tiles/s (docs/SPEED_UNIT.md,
        # test_economy_speed.RealGameSpeedScaleTest), so the engine's ~1.18-1.2 is right.
        self.near(walk_tiles_per_s("Valkyrie"), 1.2, 0.05)


if __name__ == "__main__":
    unittest.main()
