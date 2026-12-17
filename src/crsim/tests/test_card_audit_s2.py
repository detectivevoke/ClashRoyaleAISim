"""Card audit, slice 2 of 6: Dark Prince .. Goblin Curse, measured against the REAL game.

The 24 ladder cards from src/crsim/data/real_game/real_game_stats.json, sorted by display
name, positions 24-47. Every fact below is a real-game value (level 11, tournament
standard) with its source in the development notes; every test runs the engine through
its public API (Battle, play_card, _spawn, step) and measures the value.

A fact the engine does not match today is wrapped in ``mismatch("...")``, which marks the
test ``expectedFailure`` so the suite stays green while the gap stays visible. Set
CRSIM_SHOW_MISMATCHES=1 to run them as ordinary tests and see each measured engine value.
A fact whose only source is a low-confidence wiki display value that disagrees with the
shipped client table is ``skip``ped as "unverified", with both numbers in the reason.

Arena: 1,000 units per tile, 50 ms ticks; side 0 at the bottom, river y 15000-17000.
Measurements happen out of every tower's reach: on the river line y 16000 for frozen
targets (x 5000-13000), or along y 14000 for walking duels.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import SPELLS

TICK_MS = 50
SCALE = 10000          # elixir is kept in ten-thousandths
FREEZE_MS = 200000     # a waiting body: targetable, never moves or attacks
RIVER_Y = 16000
DUEL_Y = 14000


def mismatch(note):
    """Marks a real-game mismatch: ``note`` is "<what>, real <x> vs engine <y>"."""
    def wrap(test):
        test.__doc__ = "real-game mismatch: %s" % note
        if os.environ.get("CRSIM_SHOW_MISMATCHES"):
            return test
        return unittest.expectedFailure(test)
    return wrap


# ---------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------

def _battle(card, other="Knight"):
    return Battle(decks=((card,) + ("Knight",) * 7, (other,) + ("Knight",) * 7))


def _bodies(battle, side, row=None):
    return [u for u in battle.units
            if u.side == side and not u.dead and u.kind not in ("king", "princess")
            and (row is None or u.row == row)]


def _hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def _play(battle, side, card, x, y):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    if not battle.play_card(side, card, x, y):
        raise AssertionError("could not play %s" % card)


def _played(card, x=9000, y=6000):
    """Plays ``card`` for side 0 on its own half; returns (battle, bodies) one tick later."""
    battle = _battle(card)
    _play(battle, 0, card, x, y)
    battle.step()
    return battle, _bodies(battle, 0)


def _frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return _bodies(battle, side)[-1]


def _still(battle, side, card, x, y, settle=25):
    """A deployed body that stands still and never attacks (a valid chain/multi target)."""
    battle._spawn(side, card, x, y)
    unit = _bodies(battle, side)[-1]
    unit.speed_config.speed = 0
    unit.config.attacks_ground = False
    unit.config.attacks_air = False
    return unit


def _trace(card, dummy="Golem", ax=9000, ay=12000, dx=9000, dy=RIVER_Y, ticks=200):
    """Spawns ``card`` (side 0) at (ax, ay) against a frozen side-1 ``dummy``.

    Returns per-step facts, steps counted from 1 after the spawn:
      deployed  first step whose end has the attacker done deploying
      stopped   last step on which the attacker moved before its first attack
      first     first step with an attack (a projectile launched or HP lost)
      launches  steps on which the attacker launched a projectile
      drops     (step, amount) for every HP+shield loss of the dummy
    """
    battle = _battle(card, dummy)
    target = _frozen(battle, 1, dummy, dx, dy)
    battle._spawn(0, card, ax, ay)
    attacker = _bodies(battle, 0)[0]
    seen = set(p.id for p in battle.projectiles)
    last = target.hp.hit_points + target.hp.shield
    out = {"deployed": None, "launches": [], "drops": [], "unit": attacker}
    positions = [(attacker.entity.x, attacker.entity.y)]
    for step in range(1, ticks + 1):
        battle.step()
        if out["deployed"] is None and attacker.deploy_countdown <= 0:
            out["deployed"] = step
        for p in battle.projectiles:
            if p.id not in seen:
                seen.add(p.id)
                # A launch is the attacker's own shot: the sparks its impact
                # spawns (Firecracker) and a chain's hops are not launches.
                if getattr(p, "piercing", False) or getattr(p, "chained_hits", 1) > 1:
                    continue
                if p.owner is attacker or getattr(p.owner, "id", p.owner) == attacker.id:
                    out["launches"].append(step)
        positions.append((attacker.entity.x, attacker.entity.y))
        now = 0 if target.dead else target.hp.hit_points + target.hp.shield
        if now != last:
            out["drops"].append((step, last - now))
        last = now
    firsts = out["launches"][:1] + [s for s, _ in out["drops"][:1]]
    out["first"] = min(firsts) if firsts else None
    out["stopped"] = None
    if out["first"]:
        for step in range(out["first"], 0, -1):
            if positions[step] != positions[step - 1]:
                out["stopped"] = step
                break
    return out


def _first_hit_ms(trace):
    """Time from the later of (deploy done, last move) to the first attack."""
    start = max(trace["deployed"], trace["stopped"] or 0)
    return (trace["first"] - start) * TICK_MS


def _intervals_ms(steps):
    return [(b - a) * TICK_MS for a, b in zip(steps, steps[1:])]


def _first_move_ms(card):
    battle, bodies = _played(card)
    unit = bodies[0]
    last = (unit.entity.x, unit.entity.y)
    for step in range(1, 80):
        battle.step()
        now = (unit.entity.x, unit.entity.y)
        if now != last:
            return step * TICK_MS
        last = now
    return None


def _spell_drops(spell, target="Knight", x=9000, y=RIVER_Y, ticks=200):
    battle = _battle(spell, target)
    unit = _frozen(battle, 1, target, x, y)
    _play(battle, 0, spell, x, y)
    return _drops(battle, unit, ticks), unit, battle


def _spell_tower_drops(spell, ticks=200):
    battle = _battle(spell)
    tower = [u for u in battle.units if u.side == 1 and u.kind == "princess"
             and u.entity.x < 9000][0]
    _play(battle, 0, spell, tower.entity.x, tower.entity.y)
    return _drops(battle, tower, ticks)


def _drops(battle, unit, ticks):
    out, last = [], _hp(unit)
    for step in range(1, ticks + 1):
        battle.step()
        now = _hp(unit)
        if now != last:
            out.append((step, last - now))
        last = now
    return out


def _kill(battle, unit):
    unit.hp.hit_points = 0
    battle.on_death(unit)


class _Card(unittest.TestCase):
    """Shared checks for one card: ``CARD`` is the engine card key."""
    CARD = None

    def assertCost(self, cost):
        self.assertEqual(_battle(self.CARD).play_cost(0, self.CARD), cost)

    def assertBody(self, row, count, hp, speed=None, rng=None, ground=True, air=False,
                   buildings_only=False, flying=False):
        _, bodies = _played(self.CARD)
        self.assertEqual([u.row for u in bodies], [row] * count)
        unit = bodies[0]
        self.assertEqual(unit.hp.hit_points, hp, "hit points")
        if speed is not None:
            self.assertEqual(unit.speed_config.speed, speed, "speed tier")
        if rng is not None:
            self.assertEqual(unit.config.range, rng, "range")
        self.assertEqual(unit.config.attacks_ground, ground, "hits ground")
        self.assertEqual(unit.config.attacks_air, air, "hits air")
        self.assertEqual(unit.config.target_only_buildings, buildings_only, "buildings only")
        self.assertEqual(unit.entity.air, flying, "flying")


# ---------------------------------------------------------------------------------------
# troops
# ---------------------------------------------------------------------------------------

class DarkPrinceTest(_Card):
    CARD = "DarkPrince"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(4)
        self.assertBody("DarkPrince", 1, 1200, speed=60, rng=1200)

    def test_shield_240(self):
        _, bodies = _played(self.CARD)
        self.assertEqual(bodies[0].hp.shield, 240)

    def test_damage_266_every_1_4_s_area_1_1(self):
        trace = _trace(self.CARD, ay=13500, dy=RIVER_Y)
        self.assertEqual([d for _, d in trace["drops"][:4]], [266] * 4)
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:4]]), [1400] * 3)
        self.assertEqual(trace["unit"].config.area_damage_radius, 1100)

    def test_charge_hit_532(self):
        trace = _trace(self.CARD, ax=2000, ay=DUEL_Y, dx=9000, dy=DUEL_Y, ticks=150)
        self.assertEqual(trace["drops"][0][1], 532)

    def test_charge_hit_is_doubled_damage_after_a_run(self):
        # The charge happens (whatever its number): first hit after a long run is
        # bigger than a normal hit, the next ones are normal.
        trace = _trace(self.CARD, ax=2000, ay=DUEL_Y, dx=9000, dy=DUEL_Y, ticks=150)
        self.assertGreater(trace["drops"][0][1], 266)
        self.assertEqual(trace["drops"][1][1], 266)

    @unittest.skip("unverified: wiki card page first hit 0.6 s vs engine 0.4 s, which "
                   "equals the shipped table (HitSpeed 1400 - LoadTime 1000)")
    def test_first_hit_600(self):
        self.assertEqual(_first_hit_ms(_trace(self.CARD, ay=13500)), 600)

    def test_deploy_1_s(self):
        self.assertEqual(_first_move_ms(self.CARD), 1000)


class DartGoblinTest(_Card):
    CARD = "BlowdartGoblin"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(3)
        self.assertBody("BlowdartGoblin", 1, 261, speed=120, rng=6500, air=True)

    def test_hit_speed_0_8_first_hit_0_35(self):
        trace = _trace(self.CARD)
        self.assertEqual(_intervals_ms(trace["launches"][:4]), [800] * 3)
        self.assertEqual(_first_hit_ms(trace), 350)

    @unittest.skip("unverified: wiki Cards table 151 (card page 156) vs engine 143, which "
                   "equals the shipped BlowdartGoblinProjectile row (56 Common -> 143)")
    def test_damage_151(self):
        self.assertEqual(_trace(self.CARD)["drops"][0][1], 151)

    def test_damage_matches_the_shipped_row_143(self):
        self.assertEqual(_trace(self.CARD)["drops"][0][1], 143)


class ElectroDragonTest(_Card):
    CARD = "ElectroDragon"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(5)
        self.assertBody("ElectroDragon", 1, 1049, speed=60, rng=3500, air=True, flying=True)

    def test_damage_192_every_2_1_s(self):
        # Hit speed 2.1 s: wiki Cards table (the card page's 2.3 is stale).
        trace = _trace(self.CARD)
        self.assertEqual([d for _, d in trace["drops"][:3]], [192] * 3)
        self.assertEqual(_intervals_ms(trace["launches"][:2]), [2100])

    def test_stun_0_5_s(self):
        battle = _battle(self.CARD)
        knight = _still(battle, 1, "Knight", 9000, RIVER_Y)
        battle._spawn(0, self.CARD, 9000, 13500)
        for _ in range(80):
            before = _hp(knight)
            battle.step()
            if _hp(knight) < before:
                break
        self.assertEqual(knight.stun_until_ms - battle.time_ms, 500 - TICK_MS)

    def test_chains_to_three_targets(self):
        battle = _battle(self.CARD)
        knights = [_still(battle, 1, "Knight", 6000 + i * 1200, RIVER_Y) for i in range(4)]
        battle._spawn(0, self.CARD, 6000, 13800)
        for _ in range(45):
            battle.step()
        self.assertEqual(sum(1 for k in knights if _hp(k) < 1766), 3)

    @unittest.skip("unverified: wiki card page first hit 0.8 s vs engine 0.5 s, which "
                   "equals the shipped table (HitSpeed 2100 - LoadTime 1600)")
    def test_first_hit_800(self):
        self.assertEqual(_first_hit_ms(_trace(self.CARD)), 800)


class ElectroGiantTest(_Card):
    CARD = "ElectroGiant"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(7)
        self.assertBody("ElectroGiant", 1, 3952, speed=45, rng=1200, buildings_only=True)

    def test_damage_184_every_1_8_s_first_hit_1_0(self):
        trace = _trace(self.CARD, dummy="Cannon")
        self.assertEqual([d for _, d in trace["drops"][:3]], [184] * 3)
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:3]]), [1800] * 2)
        self.assertEqual(_first_hit_ms(trace), 1000)

    def test_reflects_192_to_a_melee_attacker(self):
        battle = _battle(self.CARD)
        giant = _frozen(battle, 0, self.CARD, 9000, RIVER_Y)
        battle._spawn(1, "Knight", 10600, RIVER_Y)
        knight = _bodies(battle, 1, "Knight")[0]
        drops = _drops(battle, knight, 100)
        self.assertLess(_hp(giant), 3952, "the knight must have hit the giant")
        self.assertEqual(drops[:1] and drops[0][1], 192)


class ElectroSpiritTest(_Card):
    CARD = "ElectroSpirit"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(1)
        self.assertBody("ElectroSpirit", 1, 215, speed=120, rng=2500, air=True)

    def test_damage_99_stun_and_kamikaze(self):
        battle = _battle(self.CARD)
        knight = _still(battle, 1, "Knight", 9000, RIVER_Y)
        battle._spawn(0, self.CARD, 9000, 13800)
        spirit = _bodies(battle, 0)[0]
        drops = _drops(battle, knight, 60)
        self.assertEqual(drops[0][1], 99)
        self.assertTrue(spirit.dead)
        self.assertGreater(knight.stun_until_ms, 0)

    def test_chains_to_a_second_target(self):
        battle = _battle(self.CARD)
        knights = [_still(battle, 1, "Knight", 6000 + i * 1000, RIVER_Y) for i in range(3)]
        battle._spawn(0, self.CARD, 6000, 13800)
        for _ in range(60):
            battle.step()
        self.assertGreaterEqual(sum(1 for k in knights if _hp(k) < 1766), 2)


class ElectroWizardTest(_Card):
    CARD = "ElectroWizard"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(4)
        self.assertBody("ElectroWizard", 1, 714, speed=90, rng=5000, air=True)

    def test_hit_speed_1_8_first_hit_0_6(self):
        trace = _trace(self.CARD, dummy="Knight")
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:3]]), [1800] * 2)
        self.assertEqual(_first_hit_ms(trace), 600)

    def test_lone_target_takes_both_bolts(self):
        trace = _trace(self.CARD)
        self.assertEqual(trace["drops"][0][1], 234)

    def test_hits_two_targets(self):
        battle = _battle(self.CARD)
        knights = [_still(battle, 1, "Knight", 5000 + i * 1500, RIVER_Y) for i in range(2)]
        # Out of the 3-tile spawn zap (radius 2500 + the Knight's 500): 4 tiles back.
        battle._spawn(0, self.CARD, 5000, RIVER_Y - 4000)
        for _ in range(60):
            battle.step()
        self.assertEqual([1766 - _hp(k) for k in knights], [117, 117])

    def test_deploy_zap_192(self):
        battle = _battle(self.CARD)
        knight = _frozen(battle, 1, "Knight", 9000, RIVER_Y)
        battle.sides[0].elixir = 100000
        battle._spawn(0, self.CARD, 9000, RIVER_Y - 2000)
        drops = _drops(battle, knight, 15)  # before its first normal bolt (step ~32)
        self.assertEqual(drops[:1] and drops[0][1], 192)


class EliteBarbariansTest(_Card):
    CARD = "AngryBarbarians"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(6)
        self.assertBody("AngryBarbarian", 2, 1341, speed=90, rng=1200)

    def test_damage_384_every_1_4_s_first_hit_0_5(self):
        trace = _trace(self.CARD, ay=13500)
        self.assertEqual([d for _, d in trace["drops"][:3]], [384] * 3)
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:3]]), [1400] * 2)
        self.assertEqual(_first_hit_ms(trace), 500)


class ElixirGolemTest(_Card):
    CARD = "ElixirGolem"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(3)
        self.assertBody("ElixirGolem1", 1, 1569, speed=45, rng=800, buildings_only=True)

    def test_damage_253_every_1_1_s_first_hit_0_8(self):
        trace = _trace(self.CARD, dummy="Cannon")
        self.assertEqual([d for _, d in trace["drops"][:3]], [253] * 3)
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:3]]), [1100] * 2)
        self.assertEqual(_first_hit_ms(trace), 800)

    def _split(self):
        battle = _battle(self.CARD)
        _frozen(battle, 0, self.CARD, 9000, RIVER_Y)
        battle.step()
        gains, stages = [], []
        for row in ("ElixirGolem1", "ElixirGolem2", "ElixirGolem4"):
            battle.sides[1].elixir = battle.sides[0].elixir = 0
            for unit in _bodies(battle, 0, row):
                _kill(battle, unit)
            battle.step()
            gains.append(battle.sides[1].elixir - battle.sides[0].elixir)
            for _ in range(30):
                battle.step()
            stages.append([(u.row, u.hp.maximum, u.damage, u.speed_config.speed)
                           for u in _bodies(battle, 0)])
        return gains, stages

    def test_splits_into_two_golemites_then_four_blobs(self):
        _, stages = self._split()
        self.assertEqual(stages[0], [("ElixirGolem2", 762, 128, 60)] * 2)
        self.assertEqual(stages[1], [("ElixirGolem4", 360, 64, 90)] * 4)
        self.assertEqual(stages[2], [])

    def test_gives_the_opponent_elixir(self):
        gains, _ = self._split()
        self.assertEqual(gains, [1 * SCALE, 1 * SCALE, 2 * SCALE])


class ExecutionerTest(_Card):
    CARD = "AxeMan"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(5)
        self.assertBody("AxeMan", 1, 1280, speed=60, rng=4500, air=True)

    def test_damage_179_first_hit_0_5(self):
        trace = _trace(self.CARD)
        self.assertEqual(trace["drops"][0][1], 179)
        self.assertEqual(_first_hit_ms(trace), 500)

    def test_throws_an_axe_every_2_4_s(self):
        trace = _trace(self.CARD, ticks=160)
        self.assertEqual(_intervals_ms(trace["launches"][:2]), [2400])

    def test_axe_hits_twice_per_throw(self):
        trace = _trace(self.CARD, ticks=160)
        before_second = [d for s, d in trace["drops"]
                         if len(trace["launches"]) < 2 or s < trace["launches"][1]]
        self.assertEqual(len(before_second), 2)


class FireSpiritTest(_Card):
    CARD = "FireSpirits"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(1)
        self.assertBody("FireSpirits", 1, 215, speed=120, rng=2500, air=True)

    def test_damage_215_splash_2_3_tiles_kamikaze(self):
        battle = _battle(self.CARD)
        knights = [_still(battle, 1, "Knight", 6000 + i * 1100, RIVER_Y) for i in range(4)]
        battle._spawn(0, self.CARD, 6000, 13800)
        spirit = _bodies(battle, 0)[0]
        for _ in range(60):
            battle.step()
        # Centre, 1.1 and 2.2 tiles inside the 2.3-tile splash; 3.3 tiles outside.
        self.assertEqual([1766 - _hp(k) for k in knights], [215, 215, 215, 0])
        self.assertTrue(spirit.dead)


class FirecrackerTest(_Card):
    CARD = "Firecracker"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(3)
        self.assertBody("Firecracker", 1, 304, speed=90, rng=6000, air=True)

    def test_shot_every_3_s_first_shot_0_65(self):
        trace = _trace(self.CARD)
        self.assertEqual(_intervals_ms(trace["launches"][:3]), [3000] * 2)
        self.assertEqual(_first_hit_ms(trace), 650)

    def test_shot_damages_its_target(self):
        trace = _trace(self.CARD, dummy="Knight", ticks=120)
        self.assertTrue(trace["drops"], "no damage at all")
        self.assertEqual(trace["drops"][0][1] % 64, 0)


class FishermanTest(_Card):
    CARD = "Fisherman"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(3)
        self.assertBody("Fisherman", 1, 870, speed=60, rng=1200)

    def test_damage_194_every_1_3_s_first_hit_0_1(self):
        trace = _trace(self.CARD, dummy="Knight", ay=13500)
        self.assertEqual([d for _, d in trace["drops"][:3]], [194] * 3)
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:3]]), [1300] * 2)
        self.assertEqual(_first_hit_ms(trace), 100)

    def test_hooks_a_target_5_tiles_away(self):
        # Hook Range 3.5-7, Hook Time 1.3 s (wiki): modelled by special_attacks.py.
        battle = _battle(self.CARD)
        knight = _still(battle, 1, "Knight", 9000, DUEL_Y)
        battle._spawn(0, self.CARD, 3500, DUEL_Y)
        fisherman = _bodies(battle, 0)[0]
        start = knight.entity.x
        for _ in range(80):
            battle.step()
        self.assertLess(knight.entity.x, start - 1000, "the knight was not pulled")
        self.assertLess(fisherman.entity.x, 6000)


class FlyingMachineTest(_Card):
    CARD = "DartBarrell"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(4)
        self.assertBody("DartBarrell", 1, 614, speed=90, rng=6000, air=True, flying=True)

    def test_hit_speed_1_1_first_hit_0_5(self):
        trace = _trace(self.CARD)
        self.assertEqual(_intervals_ms(trace["launches"][:3]), [1100] * 2)
        self.assertEqual(_first_hit_ms(trace), 500)

    @unittest.skip("unverified: wiki Cards table 171 vs engine 179, which equals the "
                   "shipped DartBarrellProjectile row (70 Common -> 179)")
    def test_damage_171(self):
        self.assertEqual(_trace(self.CARD)["drops"][0][1], 171)


class FurnaceTest(_Card):
    CARD = "FirespiritHut"

    def test_cost(self):
        self.assertCost(4)

    # Fixed 2026-12 (data-shipped): the FirespiritHut key plays the reworked
    # Furnace_rework troop (727 HP, speed 60, range 6, air & ground).
    def test_is_a_727_hp_moving_troop(self):
        _, bodies = _played(self.CARD)
        unit = bodies[0]
        self.assertEqual(unit.kind, "troop")
        self.assertEqual(unit.hp.hit_points, 727)
        self.assertEqual(unit.speed_config.speed, 60)

    def test_attacks_for_179(self):
        trace = _trace(self.CARD, dummy="Golem", ay=RIVER_Y - 4500)
        self.assertEqual(trace["drops"][0][1], 179)


class GiantTest(_Card):
    CARD = "Giant"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(5)
        self.assertBody("Giant", 1, 3968, speed=45, rng=1200, buildings_only=True)

    def test_damage_253_every_1_5_s_first_hit_0_5(self):
        trace = _trace(self.CARD, dummy="Cannon")
        self.assertEqual([d for _, d in trace["drops"][:3]], [253] * 3)
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:3]]), [1500] * 2)
        self.assertEqual(_first_hit_ms(trace), 500)

    def test_deploy_1_s(self):
        self.assertEqual(_first_move_ms(self.CARD), 1000)


class GiantSkeletonTest(_Card):
    CARD = "GiantSkeleton"

    def test_cost_count_hp_speed_range_targets(self):
        self.assertCost(6)
        self.assertBody("GiantSkeleton", 1, 3361, speed=60, rng=800)

    def test_damage_276_every_1_3_s_first_hit_0_3(self):
        trace = _trace(self.CARD, ay=13500)
        self.assertEqual([d for _, d in trace["drops"][:3]], [276] * 3)
        self.assertEqual(_intervals_ms([s for s, _ in trace["drops"][:3]]), [1300] * 2)
        self.assertEqual(_first_hit_ms(trace), 300)

    def _bomb(self):
        battle = _battle(self.CARD)
        skeleton = _frozen(battle, 0, self.CARD, 9000, RIVER_Y)
        knight = _frozen(battle, 1, "Knight", 11500, RIVER_Y)
        battle.step()
        _kill(battle, skeleton)
        return _drops(battle, knight, 100)

    def test_bomb_goes_off_about_3_s_after_death(self):
        drops = self._bomb()
        self.assertTrue(drops)
        self.assertAlmostEqual(drops[0][0] * TICK_MS, 3000, delta=100)

    def test_bomb_deals_688(self):
        self.assertEqual(self._bomb()[0][1], 688)


# ---------------------------------------------------------------------------------------
# buildings
# ---------------------------------------------------------------------------------------

class ElixirCollectorTest(_Card):
    CARD = "ElixirCollector"

    def test_cost_hp_lifetime(self):
        self.assertCost(6)
        _, bodies = _played(self.CARD)
        self.assertEqual(bodies[0].hp.hit_points, 1070)
        self.assertEqual(bodies[0].life_time, 110000)  # 1:50 since 2026-10-05

    def test_pumps_one_elixir_per_15_s(self):
        battle, _ = _played(self.CARD)
        pumped = 0
        for _ in range(int(32000 / TICK_MS)):
            before = battle.sides[0].elixir = 0
            battle.step()
            # regeneration is ~178 a tick; a pump is a whole elixir
            if battle.sides[0].elixir - before >= SCALE:
                pumped += 1
        self.assertEqual(pumped, 2)


class GoblinCageTest(_Card):
    CARD = "GoblinCage"

    def test_cost_hp_lifetime_and_brawler(self):
        self.assertCost(4)
        battle, bodies = _played(self.CARD, y=9000)
        self.assertEqual([u.row for u in bodies], ["GoblinCage"])
        self.assertEqual(bodies[0].hp.hit_points, 780)
        steps = 0
        while not _bodies(battle, 0, "GoblinBrawler") and steps < 600:
            battle.step()
            steps += 1
        # 1 s deploy + 20 s lifetime, then the Brawler comes out
        self.assertAlmostEqual(steps * TICK_MS, 21000, delta=200)
        brawler = _bodies(battle, 0, "GoblinBrawler")[0]
        self.assertEqual((brawler.damage, brawler.config.hit_speed,
                          brawler.speed_config.speed, brawler.config.range),
                         (337, 1100, 90, 800))

    @unittest.skip("unverified: wiki Cards table Goblin Brawler 1080 HP vs engine 1121, "
                   "which equals the shipped GoblinBrawler row (438 Common)")
    def test_brawler_hp_1080(self):
        battle = _battle(self.CARD)
        cage = _frozen(battle, 0, self.CARD, 9000, RIVER_Y)
        _kill(battle, cage)
        for _ in range(20):
            battle.step()
        self.assertEqual(_bodies(battle, 0, "GoblinBrawler")[0].hp.hit_points, 1080)


# ---------------------------------------------------------------------------------------
# spells
# ---------------------------------------------------------------------------------------

class EarthquakeTest(_Card):
    CARD = "Earthquake"

    def test_cost_radius_three_hits_and_slow(self):
        self.assertCost(3)
        self.assertEqual(SPELLS["Earthquake"]["radius"], 3500)
        drops, knight, _ = _spell_drops(self.CARD)
        self.assertEqual(len(drops), 3)
        self.assertEqual(_intervals_ms([s for s, _ in drops]), [1000] * 2)
        self.assertAlmostEqual(knight.slow_multiplier, 0.5)  # -50%

    def test_does_not_hit_air(self):
        drops, _, _ = _spell_drops(self.CARD, target="MegaMinion")
        self.assertEqual(drops, [])

    def test_damage_81_per_hit(self):
        drops, _, _ = _spell_drops(self.CARD)
        self.assertEqual([d for _, d in drops], [81] * 3)

    def test_tower_damage_49_per_hit(self):
        self.assertEqual([d for _, d in _spell_tower_drops(self.CARD)], [49] * 3)


class FireballTest(_Card):
    CARD = "Fireball"

    def test_cost_damage_tower_damage_radius(self):
        self.assertCost(4)
        self.assertEqual(SPELLS["Fireball"]["radius"], 2500)
        drops, _, _ = _spell_drops(self.CARD)
        self.assertEqual([d for _, d in drops], [688])
        self.assertEqual([d for _, d in _spell_tower_drops(self.CARD)], [159])


class FreezeTest(_Card):
    CARD = "Freeze"

    def test_cost_and_radius(self):
        self.assertCost(4)
        self.assertEqual(SPELLS["Freeze"]["radius"], 3000)

    def test_damage_148(self):
        drops, _, _ = _spell_drops(self.CARD)
        self.assertEqual([d for _, d in drops], [148])

    @mismatch("crown-tower damage, real 38 (Cards table) vs engine 56")
    def test_tower_damage_38(self):
        self.assertEqual([d for _, d in _spell_tower_drops(self.CARD)], [38])

    def test_freezes_for_3_5_s(self):
        _, knight, battle = _spell_drops(self.CARD, ticks=1)
        self.assertEqual(knight.stun_until_ms, 3500)


class GiantSnowballTest(_Card):
    CARD = "Snowball"

    def test_cost_damage_radius(self):
        self.assertCost(2)
        self.assertEqual(SPELLS["Snowball"]["radius"], 2500)
        drops, _, _ = _spell_drops(self.CARD)
        self.assertEqual([d for _, d in drops], [179])

    def test_tower_damage_45(self):
        self.assertEqual([d for _, d in _spell_tower_drops(self.CARD)], [45])

    def _walker(self):
        battle = _battle(self.CARD)
        battle._spawn(1, "Knight", 9000, 22000)
        knight = _bodies(battle, 1, "Knight")[0]
        for _ in range(25):
            battle.step()
        _play(battle, 0, self.CARD, 9000, 21000)
        while _hp(knight) == 1766:
            battle.step()
        return battle, knight

    # Was a MISMATCH (full stop / stun for 2.45 s); fixed on main by cc1c6bc
    # (projectile slow TargetBuffs become slows, only freezes stay stuns).
    def test_hit_target_keeps_walking_slowed(self):
        # Skip the first second (knockback), then the knight must still walk: an
        # unslowed Knight covers ~760 units a second here, -30% about 530.
        battle, knight = self._walker()
        for _ in range(20):
            battle.step()
        start = knight.entity.y
        for _ in range(20):
            battle.step()
        self.assertGreater(start - knight.entity.y, 300, "the knight stopped")

    def test_effect_lasts_3_s(self):
        battle, knight = self._walker()
        hit_ms = battle.time_ms
        until = max(knight.stun_until_ms, knight.slow_until_ms)
        self.assertAlmostEqual(until - hit_ms, 3000, delta=TICK_MS)


class GoblinBarrelTest(_Card):
    CARD = "GoblinBarrel"

    def test_cost_three_goblins_125_damage(self):
        self.assertCost(3)
        battle = _battle(self.CARD)
        tower = [u for u in battle.units if u.side == 1 and u.kind == "princess"
                 and u.entity.x < 9000][0]
        _play(battle, 0, self.CARD, tower.entity.x, tower.entity.y)
        goblins = []
        for _ in range(80):
            battle.step()
            goblins = _bodies(battle, 0, "Goblin")
            if goblins:
                break
        self.assertEqual(len(goblins), 3)
        self.assertEqual([(g.hp.hit_points, g.damage, g.speed_config.speed) for g in goblins],
                         [(202, 125, 120)] * 3)


class GoblinCurseTest(_Card):
    CARD = "GoblinCurse"

    def test_cost(self):
        self.assertCost(2)

    def test_damages_a_troop_in_its_radius(self):
        drops, _, _ = _spell_drops(self.CARD)
        self.assertGreater(sum(d for _, d in drops), 0)


if __name__ == "__main__":
    unittest.main()
