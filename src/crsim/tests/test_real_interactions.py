"""Real-game INTERACTIONS (not card stats) vs the engine.

Each test is one interaction whose real-game behaviour is documented by
Supercell patch notes, the Clash Royale wiki, RoyaleAPI or long-standing
community testing.  A test the engine fails is ``@unittest.expectedFailure``
with a docstring ``real-game mismatch: <what>, real <x> vs engine <y>``.
Sources, confidence and likely root causes: docs/REAL_INTERACTIONS.md.

This file only adds facts that test_real_engagements.py and
test_real_game_mechanics.py do not already pin (Hog river jump, Knight on the
bridge, Minions over the river, Giant/Lava Hound ignoring troops, centre Cannon
pulling a Hog, Log pushing a Giant, Log/Earthquake vs air, Zap vs air, Zap
resetting Sparky and Inferno, Tornado waking the King, Fireball pushing a
Knight but not a Giant, Freeze stopping a tower, King activation by spells and
by a lost princess).

Level 11 everywhere, 50 ms ticks, 1000 arena units per tile.  Side 0 plays from
the bottom (y < 15000), side 1 from the top; the river is y 15000-17000; the
bridges are x 2000-5000 (left) and 13000-16000 (right).
"""

import os
import sys
import unittest
from math import hypot

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, TICK_MS

FREEZE_MS = 200000  # a waiting body: targetable, never moves or attacks
PRINCESS_HP = 3052
KING_HP = 4824


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _battle(cards0, cards1=None):
    cards1 = cards1 or cards0
    deck0 = tuple(cards0) + ("Knight",) * (8 - len(cards0))
    deck1 = tuple(cards1) + ("Knight",) * (8 - len(cards1))
    return Battle(decks=(deck0, deck1))


def _play(battle, side, card, x, y):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    return battle.play_card(side, card, x, y)


def _units(battle, side=None, row=None):
    return [u for u in battle.units
            if (side is None or u.side == side)
            and (row is None or u.card == row or u.row == row)
            and not u.dead and u.kind not in ("king", "princess")]


def _first(battle, side, row, limit=60):
    for _ in range(limit):
        found = _units(battle, side, row)
        if found:
            return found[0]
        battle.step()
    raise AssertionError("no %s for side %d" % (row, side))


def _spawn(battle, side, card, x, y, **kw):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y, **kw)
    return [u for u in battle.units if u.id not in before]


def _frozen(battle, side, card, x, y):
    return _spawn(battle, side, card, x, y, wait_ms=FREEZE_MS)[0]


def _step(battle, ticks):
    for _ in range(ticks):
        battle.step()


def _tower(battle, side, slot):
    return [u for u in battle.units if u.side == side and getattr(u, "slot", None) == slot][0]


def _hp(unit):
    return 0 if unit.dead or unit.hp is None else unit.hp.hit_points


def _target(battle, unit):
    ref = unit.target.reference
    return None if ref is None else battle.view_unit(ref)


def _park_towers(battle, side):
    """Stops a side's princess towers from shooting (the King sleeps anyway).

    A parked princess is in the waiting state, as test_real_engagements parks
    them; it stays a building other troops can target."""
    for slot in ("left", "right"):
        tower = _tower(battle, side, slot)
        tower.entity.state = S.WAITING_TO_DEPLOY
        tower.wait_countdown = FREEZE_MS


def _moved(unit, start):
    return hypot(unit.entity.x - start[0], unit.entity.y - start[1])


# ---------------------------------------------------------------------------
# 1. Targeting: lock-on, distraction, sight, retarget
# ---------------------------------------------------------------------------

class LockOnTest(unittest.TestCase):
    def test_troop_attacking_a_tower_ignores_a_new_enemy_troop(self):
        """I1: once a troop is hitting a target it keeps it until the target dies,
        leaves range, or the attacker is reset (stun/freeze/knockback)."""
        battle = _battle(["MiniPekka"])
        _park_towers(battle, 1)
        pekka = _spawn(battle, 0, "MiniPekka", 14500, 23500, deploy_ms=0)[0]
        tower = _tower(battle, 1, "right")
        for _ in range(200):
            battle.step()
            if _hp(tower) < PRINCESS_HP:
                break
        self.assertIs(_target(battle, pekka), tower)
        decoy = _frozen(battle, 1, "Knight", pekka.entity.x + 1200, pekka.entity.y)
        _step(battle, 60)
        self.assertIs(_target(battle, pekka), tower)
        self.assertEqual(_hp(decoy), 1766)

    def test_walking_troop_is_distracted_by_a_troop_in_sight(self):
        """I2: a troop still walking to a tower turns on an enemy troop that enters
        its sight range (the basis of kiting/distraction)."""
        battle = _battle(["Knight"])
        _park_towers(battle, 0)
        knight = _spawn(battle, 0, "Knight", 14500, 9000, deploy_ms=0)[0]
        decoy = _frozen(battle, 1, "Knight", 11500, 11000)  # ~3.6 tiles away
        _step(battle, 120)
        self.assertLess(_hp(decoy), 1766)
        self.assertLess(knight.entity.x, 13500)

    def test_walking_troop_ignores_a_troop_beyond_sight(self):
        """I3: Knight sight range is 5.5 tiles; a troop 8 tiles off its path is ignored."""
        battle = _battle(["Knight"])
        _park_towers(battle, 0)
        knight = _spawn(battle, 0, "Knight", 14500, 9000, deploy_ms=0)[0]
        decoy = _frozen(battle, 1, "Knight", 6500, 9000)
        _step(battle, 60)
        self.assertIsNot(_target(battle, knight), decoy)
        self.assertEqual(_hp(decoy), 1766)

    def test_retarget_to_closest_after_a_kill(self):
        """I4: a troop whose target dies picks the closest remaining enemy."""
        battle = _battle(["Musketeer"])
        musk = _spawn(battle, 0, "Musketeer", 9000, 9000, deploy_ms=0)[0]
        near = _frozen(battle, 1, "Skeleton", 9000, 12000)
        mid = _frozen(battle, 1, "Knight", 9000, 13500)
        far = _frozen(battle, 1, "Knight", 9000, 14800)
        for _ in range(200):
            battle.step()
            if near.dead:
                break
        self.assertTrue(near.dead)
        _step(battle, 3)
        self.assertIs(_target(battle, musk), mid)
        self.assertEqual(_hp(far), 1766)

    def test_hog_rider_ignores_troops(self):
        """I5: Hog Rider targets buildings only; a Knight in its path is not hit."""
        battle = _battle(["Knight"], ["HogRider"])
        _park_towers(battle, 0)
        _spawn(battle, 1, "HogRider", 14500, 18500, deploy_ms=0)
        knight = _frozen(battle, 0, "Knight", 15500, 12000)
        _step(battle, 200)
        self.assertEqual(_hp(knight), 1766)

    def test_centre_building_pulls_a_giant_off_the_tower(self):
        """I6: a building 4 tiles from the river in the centre pulls a Giant from
        the bridge (sight 7.5 tiles), so no princess tower is touched."""
        battle = _battle(["Cannon"], ["Giant"])
        giant = _spawn(battle, 1, "Giant", 14500, 17500, deploy_ms=0)[0]
        _step(battle, 20)
        self.assertTrue(_play(battle, 0, "Cannon", 9000, 11500))
        cannon = _first(battle, 0, "Cannon")
        targeted = False
        for _ in range(500):
            battle.step()
            targeted = targeted or _target(battle, giant) is cannon
            if cannon.dead or giant.dead:
                break
        # The Giant spent itself on the Cannon (well inside the Cannon's 30 s
        # life) and no princess was touched meanwhile.
        self.assertTrue(targeted)
        self.assertTrue(cannon.dead or giant.dead)
        self.assertLess(battle.tick, 400)
        self.assertEqual(_hp(_tower(battle, 0, "right")), PRINCESS_HP)
        self.assertEqual(_hp(_tower(battle, 0, "left")), PRINCESS_HP)

    def test_giant_locked_on_a_tower_ignores_a_new_building(self):
        """I7: a Giant already hitting a tower is not pulled by a building placed
        afterwards (lock-on applies to building-targeters too)."""
        battle = _battle(["Cannon"], ["Giant"])
        _park_towers(battle, 0)
        giant = _spawn(battle, 1, "Giant", 14500, 9500, deploy_ms=0)[0]
        tower = _tower(battle, 0, "right")
        for _ in range(200):
            battle.step()
            if _hp(tower) < PRINCESS_HP:
                break
        self.assertIs(_target(battle, giant), tower)
        self.assertTrue(_play(battle, 0, "Cannon", 12500, 9500))
        _step(battle, 80)
        self.assertIs(_target(battle, giant), tower)


# ---------------------------------------------------------------------------
# 2. Crown tower targeting and King activation
# ---------------------------------------------------------------------------

class TowerTargetingTest(unittest.TestCase):
    def test_tower_picks_the_closest_troop(self):
        """T1: a crown tower acquires the closest enemy in range."""
        battle = _battle(["Knight"])
        tower = _tower(battle, 1, "right")
        far = _frozen(battle, 0, "Knight", 14500, 19500)    # 6 tiles
        near = _frozen(battle, 0, "Knight", 14500, 22000)   # 3.5 tiles
        _step(battle, 40)
        self.assertIs(_target(battle, tower), near)
        self.assertEqual(_hp(far), 1766)

    def test_tower_stays_locked_when_a_closer_troop_arrives(self):
        """T2: a crown tower keeps shooting its target (the tank) even when another
        troop comes closer; it only switches when the target dies or leaves range."""
        battle = _battle(["Giant", "Skeletons"])
        tower = _tower(battle, 1, "right")
        giant = _frozen(battle, 0, "Giant", 14500, 19500)
        _step(battle, 40)
        self.assertIs(_target(battle, tower), giant)
        skeleton = _frozen(battle, 0, "Skeleton", 14500, 23000)
        _step(battle, 60)
        self.assertIs(_target(battle, tower), giant)
        self.assertEqual(_hp(skeleton), 81)

    def test_king_stays_asleep_with_a_troop_in_its_range(self):
        """T3: the King only wakes on damage or a lost princess; a troop merely
        standing in its range does not wake it."""
        battle = _battle(["Knight"])
        king = _tower(battle, 1, "king")
        _frozen(battle, 0, "Knight", 9000, 24500)  # 4.5 tiles from the King
        _step(battle, 100)
        self.assertTrue(king.hold_fire)
        self.assertEqual(_hp(king), KING_HP)


# ---------------------------------------------------------------------------
# 3. Pushback / knockback
# ---------------------------------------------------------------------------

def _push_distance(spell, victim, aim_dy=0, ticks=80):
    battle = _battle([spell], [victim])
    unit = _frozen(battle, 1, victim, 9000, 22000)
    start = (unit.entity.x, unit.entity.y)
    _play(battle, 0, spell, 9000, 22000 + aim_dy)
    _step(battle, ticks)
    return _moved(unit, start)


class PushbackTest(unittest.TestCase):
    def test_fireball_knockback_is_about_one_tile(self):
        """P1: Fireball pushback 1 tile since Aug 2022 (was 1.8)."""
        self.assertAlmostEqual(_push_distance("Fireball", "Knight", aim_dy=-1000), 1000, delta=250)

    def test_log_knockback_is_about_0_7_tiles(self):
        """P2: The Log pushes ground troops back ~0.7 tiles."""
        self.assertAlmostEqual(_push_distance("LogProjectileRolling", "Knight", aim_dy=-2000),
                               700, delta=250)

    def test_log_pushes_a_golem(self):
        """P3: The Log knocks back every ground troop, Golem included."""
        self.assertGreater(_push_distance("LogProjectileRolling", "Golem", aim_dy=-2000), 300)

    def test_snowball_pushes_a_knight(self):
        """P4: Giant Snowball knocks back (and slows) light/medium troops."""
        self.assertGreater(_push_distance("Snowball", "Knight", aim_dy=-1000), 300)

    def test_snowball_does_not_push_a_golem(self):
        """P5: heavy troops (Golem, Giant, P.E.K.K.A ...) ignore Snowball knockback."""
        self.assertEqual(_push_distance("Snowball", "Golem", aim_dy=-1000), 0)

    def test_tornado_pulls_an_air_troop(self):
        """P6: Tornado affects air and ground alike."""
        self.assertGreater(_push_distance("Tornado", "BabyDragon", aim_dy=-2500, ticks=30), 500)

    def test_tornado_moves_a_golem(self):
        """P7: Tornado drags even the heaviest troops (it is the classic way to
        pull a Golem/Hog onto the King)."""
        self.assertGreater(_push_distance("Tornado", "Golem", aim_dy=-2500, ticks=30), 300)

    def test_mega_knight_landing_pushes_back_troops(self):
        """P8: the Mega Knight's deploy landing knocks nearby troops away
        (a heavy Golem stays put)."""
        battle = _battle(["MegaKnight"], ["Knight"])
        _park_towers(battle, 0)
        skel = _frozen(battle, 1, "Knight", 10000, 12000)
        golem = _frozen(battle, 1, "Golem", 8000, 12000)
        start = (skel.entity.x, skel.entity.y)
        gstart = (golem.entity.x, golem.entity.y)
        self.assertTrue(_play(battle, 0, "MegaKnight", 9000, 12000))
        _step(battle, 25)
        self.assertLess(_hp(skel), 1766)
        self.assertGreater(_moved(skel, start), 300)
        self.assertEqual(_moved(golem, gstart), 0)

    def test_bowler_boulder_pushes_a_still_troop_away(self):
        """Fixed (physics-fix: line projectiles push along their travel). Was: the Bowler's boulder rolls through its line and knocks
        each troop back ~1 tile along its travel, real ~1000 away from the Bowler
        vs engine 0 (the boulder lands as a point impact on the target's centre,
        and the push is away from that point, so a centred victim gets no push)."""
        battle = _battle(["Bowler"], ["Knight"])
        _park_towers(battle, 0)
        battle._spawn(0, "Bowler", 9000, 9000, deploy_ms=0)
        knight = _frozen(battle, 1, "Knight", 9000, 12500)
        start = (knight.entity.x, knight.entity.y)
        _step(battle, 40)
        self.assertLess(_hp(knight), 1766)
        self.assertGreater(knight.entity.y - start[1], 600)

    def test_bowler_boulder_never_pulls_a_walking_troop_toward_it(self):
        """Fixed (physics-fix). Was: the boulder's knockback is along its travel (away
        from the Bowler), real +y ~1000 vs engine about -1000: a walking Knight
        that has moved past the impact point is pushed TOWARD the Bowler."""
        battle = _battle(["Bowler"], ["Knight"])
        _park_towers(battle, 0)
        _park_towers(battle, 1)
        battle._spawn(0, "Bowler", 9000, 9000, deploy_ms=0)
        knight = _spawn(battle, 1, "Knight", 9000, 14000, deploy_ms=0)[0]
        jumps = []
        last_y, last_hp = knight.entity.y, _hp(knight)
        for _ in range(60):
            battle.step()
            if _hp(knight) < last_hp and last_hp == 1766:
                jumps.append(knight.entity.y - last_y)
            last_y, last_hp = knight.entity.y, _hp(knight)
        self.assertTrue(jumps)
        self.assertGreater(jumps[0], 0)


# ---------------------------------------------------------------------------
# 4. River crossing
# ---------------------------------------------------------------------------

def _river_xs(row, x=9000, y=18500, ticks=300):
    """x positions of one side-1 ``row`` body while it is over the river.

    The body is spawned whole (not through its card) so a multi-body card's
    formation does not move it onto a bridge line before it starts."""
    battle = _battle(["Knight"])
    _park_towers(battle, 0)
    unit = _spawn(battle, 1, row, x, y, deploy_ms=0)[0]
    xs = []
    for _ in range(ticks):
        battle.step()
        if unit.dead:
            break
        if 15000 <= unit.entity.y <= 17000:
            xs.append(unit.entity.x)
    return xs


def _off_bridge(xs):
    return bool(xs) and any(not (2000 <= x <= 5000 or 13000 <= x <= 16000) for x in xs)


class RiverTest(unittest.TestCase):
    def test_royal_hogs_jump_the_river(self):
        """R1: Royal Hogs jump the river like the Hog Rider."""
        self.assertTrue(_off_bridge(_river_xs("RoyalHog")))

    def test_ram_rider_jumps_the_river(self):
        """R2: Ram Rider's ram jumps the river ("rams can jump", Feb 2022 notes)."""
        self.assertTrue(_off_bridge(_river_xs("Ram")))

    def test_prince_jumps_the_river(self):
        """R3: Prince jumps the river since the Feb 2022 balance update."""
        self.assertTrue(_off_bridge(_river_xs("Prince")))

    def test_dark_prince_jumps_the_river(self):
        """R4: Dark Prince jumps the river since the Feb 2022 balance update."""
        self.assertTrue(_off_bridge(_river_xs("DarkPrince")))

    def test_knight_does_not_jump(self):
        """R5 (control): a walker from the same spot uses the bridge."""
        xs = _river_xs("Knight")
        self.assertTrue(xs)
        self.assertFalse(_off_bridge(xs))


# ---------------------------------------------------------------------------
# 5. Lane choice / bridge pathing
# ---------------------------------------------------------------------------

class LaneTest(unittest.TestCase):
    def _crossing_x(self, x):
        battle = _battle(["Knight"])
        knight = _spawn(battle, 0, "Knight", x, 12000, deploy_ms=0)[0]
        for _ in range(300):
            battle.step()
            if 15000 <= knight.entity.y <= 17000:
                return knight.entity.x
        return None

    def test_left_of_centre_takes_the_left_bridge(self):
        """L1: the arena centre line splits the lanes."""
        self.assertLess(self._crossing_x(8500), 5500)

    def test_right_of_centre_takes_the_right_bridge(self):
        self.assertGreater(self._crossing_x(9500), 12500)

    def test_lane_with_a_fallen_tower_leads_to_the_king(self):
        """L2: a troop in the lane of a destroyed princess goes for the King."""
        battle = _battle(["Zap", "Knight"])
        # 40: the live Zap deals 48 to a crown tower (June 2026 notes; it was
        # 58 on the 2023 row, which this test's 50 relied on).
        _tower(battle, 1, "right").hp.hit_points = 40
        _play(battle, 0, "Zap", 14500, 25500)
        _step(battle, 40)
        self.assertEqual(battle.crowns(0), 1)
        knight = _spawn(battle, 0, "Knight", 14500, 18500, deploy_ms=0)[0]
        king = _tower(battle, 1, "king")
        for _ in range(500):
            battle.step()
            if _hp(king) < KING_HP or knight.dead:
                break
        self.assertLess(_hp(king), KING_HP)
        self.assertEqual(_hp(_tower(battle, 1, "left")), PRINCESS_HP)


# ---------------------------------------------------------------------------
# 6. Spell target rules (ground vs air)
# ---------------------------------------------------------------------------

def _spell_on(spell, target, ticks=200):
    battle = _battle([spell], [target])
    unit = _frozen(battle, 1, target, 9000, 22000)
    aim = 20000 if spell in ("LogProjectileRolling", "BarbLog") else 22000
    assert _play(battle, 0, spell, 9000, aim), spell
    _step(battle, ticks)
    return unit, _hp(unit)


class SpellAirTest(unittest.TestCase):
    def test_fireball_hits_air(self):
        unit, hp = _spell_on("Fireball", "Minion")
        self.assertEqual(hp, 0)

    def test_poison_hits_air(self):
        unit, hp = _spell_on("Poison", "BabyDragon")
        self.assertLess(hp, unit.hp.maximum if unit.hp else 1152)

    def test_barbarian_barrel_does_not_hit_air(self):
        unit, hp = _spell_on("BarbLog", "Minion")
        self.assertEqual(hp, 230)

    def test_freeze_stops_an_air_troop(self):
        """Freeze affects air troops (a frozen Minion does not move)."""
        battle = _battle(["Freeze"], ["Minions"])
        _play(battle, 1, "Minions", 9000, 22000)
        minion = _first(battle, 1, "Minion")
        _step(battle, 25)
        _play(battle, 0, "Freeze", minion.entity.x, minion.entity.y)
        _step(battle, 3)
        start = (minion.entity.x, minion.entity.y)
        _step(battle, 30)
        self.assertEqual(_moved(minion, start), 0)


# ---------------------------------------------------------------------------
# 7. Resets (Inferno Tower ramp)
# ---------------------------------------------------------------------------

def _inferno_after(spell, at_offset=2):
    """Lets an Inferno Tower ramp to its top stage on a frozen Golem, then side 1
    applies ``spell`` on the Inferno.  Both bodies get huge HP so neither the
    spell nor the beam kills anything.  Returns (base hits, top, tick the top
    stage was reached, hits of the run with the spell)."""
    def run(apply):
        battle = _battle(["InfernoTower"], [spell] if apply else ["Knight"])
        battle._spawn(0, "InfernoTower", 9000, 11000, deploy_ms=0)
        inferno = _units(battle, 0, "InfernoTower")[0]
        inferno.hp.hit_points = 10 ** 6
        golem = _frozen(battle, 1, "Golem", 9000, 14000)
        golem.hp.hit_points = 10 ** 6
        hits, last = [], _hp(golem)
        for tick in range(240):
            if apply and tick == apply:
                if spell == "ElectroWizard":
                    # Spawned, not played: side 1 cannot play on side 0's half.
                    battle._spawn(1, spell, inferno.entity.x, inferno.entity.y + 2000)
                else:
                    aim = inferno.entity.y - 2000 if spell == "LogProjectileRolling" else inferno.entity.y
                    assert _play(battle, 1, spell, inferno.entity.x, aim), spell
            battle.step()
            now = _hp(golem)
            if now != last:
                hits.append((tick, last - now))
            last = now
        return hits
    base = run(None)
    top = max(d for _, d in base)
    reached = next(t for t, d in base if d == top)
    return base, top, reached, run(reached + at_offset)


class ResetTest(unittest.TestCase):
    def _reset(self, spell, settle):
        base, top, reached, after = _inferno_after(spell)
        later = [d for t, d in after if t > reached + settle]
        self.assertTrue(later)
        return min(d for _, d in base), top, later[0]

    def test_freeze_resets_the_inferno_ramp(self):
        """X1: Freeze resets an Inferno Tower's ramp."""
        low, top, first = self._reset("Freeze", settle=90)
        self.assertEqual(first, low)

    def test_lightning_resets_the_inferno_ramp(self):
        """real-game mismatch: Lightning stuns (0.5 s) and resets an Inferno Tower,
        real first beam hit after = stage 1 vs engine stage 3 (1024): the
        Lightning row carries no stun buff in the engine."""
        low, top, first = self._reset("Lightning", settle=30)
        self.assertEqual(first, low)

    def test_lightning_resets_the_inferno_dragon_ramp(self):
        """Lightning's 0.5 s stun resets an Inferno Dragon's beam to stage 1 (CR wiki)."""
        def run(at=None):
            battle = _battle(["Knight"], ["Lightning"])
            battle._spawn(0, "InfernoDragon", 9000, 12000, deploy_ms=0)
            dragon = _units(battle, 0, "InfernoDragon")[0]
            dragon.hp.hit_points = 10 ** 6
            golem = _frozen(battle, 1, "Golem", 9000, 14000)
            golem.hp.hit_points = 10 ** 6
            hits, last = [], _hp(golem)
            for tick in range(240):
                if tick == at:
                    assert _play(battle, 1, "Lightning", dragon.entity.x, dragon.entity.y)
                battle.step()
                now = _hp(golem)
                if now != last:
                    hits.append((tick, last - now))
                last = now
            return hits
        base = run()
        top = max(d for _, d in base)
        reached = next(t for t, d in base if d == top)
        # First bolt lands 0.5 s after the cast, the stun lasts 0.5 s more.
        later = [d for t, d in run(reached + 2) if t > reached + 2 + 1000 // TICK_MS]
        self.assertTrue(later)
        self.assertEqual(later[0], min(d for _, d in base))

    def test_lightning_resets_sparky_charge(self):
        """Lightning stuns Sparky 0.5 s and resets her charge: the next shot needs
        the bolt (0.5 s), the stun (0.5 s) and a full 3 s load again (CR wiki)."""
        def run(at=None):
            battle = _battle(["Knight"], ["Lightning"])
            battle._spawn(0, "Sparky", 9000, 12000)
            sparky = _units(battle, 0)[0]
            golem = _frozen(battle, 1, "Golem", 9000, 16500)
            golem.hp.hit_points = 10 ** 6
            shots, last = [], _hp(golem)
            for tick in range(300):
                if tick == at:
                    assert _play(battle, 1, "Lightning", sparky.entity.x, sparky.entity.y)
                battle.step()
                if _hp(golem) < last - 300:
                    shots.append(tick)
                last = _hp(golem)
            return shots
        base = run()
        cast = base[1] - 20
        struck = run(cast)
        self.assertEqual(struck[0], base[0])
        self.assertGreaterEqual(struck[1], cast + (500 + 500 + 3000) // TICK_MS)

    def test_electro_wizard_resets_the_inferno_ramp(self):
        """X3: Electro Wizard's deploy zap / stun hits reset the Inferno ramp."""
        low, top, first = self._reset("ElectroWizard", settle=45)
        self.assertEqual(first, low)

    def test_fireball_does_not_reset_the_inferno_ramp(self):
        """X4: Fireball has no stun; a building is not knocked back: no reset."""
        low, top, first = self._reset("Fireball", settle=40)
        self.assertEqual(first, top)

    def test_log_does_not_reset_the_inferno_ramp(self):
        """X5: The Log neither stuns nor moves a building: no reset."""
        low, top, first = self._reset("LogProjectileRolling", settle=40)
        self.assertEqual(first, top)


# ---------------------------------------------------------------------------
# 8. Deploy time vs spells
# ---------------------------------------------------------------------------

class DeployTimingTest(unittest.TestCase):
    def test_zap_lands_almost_instantly(self):
        """D1: Zap has no travel time: damage within ~0.25 s of the cast."""
        battle = _battle(["Zap"])
        knight = _frozen(battle, 1, "Knight", 9000, 22000)
        _play(battle, 0, "Zap", 9000, 22000)
        for tick in range(20):
            battle.step()
            if _hp(knight) < 1766:
                break
        self.assertLessEqual(tick, 250 // TICK_MS)

    def test_fireball_has_travel_time(self):
        """D2: Fireball flies from the King Tower; a cross-arena cast lands after
        well over half a second."""
        battle = _battle(["Fireball"])
        knight = _frozen(battle, 1, "Knight", 9000, 22000)
        _play(battle, 0, "Fireball", 9000, 22000)
        for tick in range(100):
            battle.step()
            if _hp(knight) < 1766:
                break
        self.assertGreater(tick, 500 // TICK_MS)

    def test_zap_kills_a_skeleton_army_while_it_deploys(self):
        """D3: deploying troops are hittable: Zap on a landing Skeleton Army."""
        battle = _battle(["Zap"], ["SkeletonArmy"])
        _play(battle, 1, "SkeletonArmy", 9000, 22000)
        _first(battle, 1, "Skeleton")
        _play(battle, 0, "Zap", 9000, 22000)
        _step(battle, 15)
        self.assertEqual(len(_units(battle, 1, "Skeleton")), 0)

    def test_tower_shoots_a_deploying_troop(self):
        """D4: a crown tower already fires at a troop during its deploy time."""
        battle = _battle(["Golem"])
        golem = _spawn(battle, 0, "Golem", 14500, 21500)[0]  # Golem deploy 3 s
        _step(battle, 50)
        self.assertLess(_hp(golem), golem.hp.maximum)


# ---------------------------------------------------------------------------
# 9. Elixir
# ---------------------------------------------------------------------------

class ElixirTest(unittest.TestCase):
    @staticmethod
    def _gain(card, kill_rows):
        battle = _battle([card], ["Knight"])
        _spawn(battle, 0, card, 9000, 9000, deploy_ms=0)
        regen_ref = _battle(["Knight"])
        # Both sides start empty so 10 s of regeneration (about 3.6) plus any payout
        # stays under the 10-elixir cap; from the starting 6 both battles capped and
        # the Elixir Golem's 4 measured as 0.44.
        battle.sides[1].elixir = regen_ref.sides[1].elixir = 0
        before = battle.sides[1].elixir
        ref_before = regen_ref.sides[1].elixir
        killed = 0
        for _ in range(200):
            alive = [u for u in _units(battle, 0) if u.row in kill_rows]
            for u in alive:
                u.hp.hit_points = 0
                battle.on_death(u)
                killed += 1
            battle.step()
            regen_ref.step()
        gained = (battle.sides[1].elixir - before) - (regen_ref.sides[1].elixir - ref_before)
        return gained / 10000.0, killed

    def test_killing_a_normal_troop_gives_no_elixir(self):
        gained, killed = self._gain("Knight", ("Knight",))
        self.assertEqual(killed, 1)
        self.assertEqual(gained, 0)

    def test_elixir_golem_gives_the_opponent_4_elixir(self):
        """Elixir Golem pays the opponent 1 + 2x0.5 + 4x0.5 = 4 elixir as it is
        destroyed (Battle._death_reward reads ManaOnDeathForOpponent)."""
        gained, killed = self._gain("ElixirGolem", ("ElixirGolem1", "ElixirGolem2", "ElixirGolem4"))
        self.assertEqual(killed, 7)
        self.assertAlmostEqual(gained, 4.0, delta=0.05)


# ---------------------------------------------------------------------------
# 10. Splash centre
# ---------------------------------------------------------------------------

class SplashTest(unittest.TestCase):
    def test_valkyrie_hits_behind_herself(self):
        """S1: Valkyrie's spin is a 360-degree area centred on her."""
        battle = _battle(["Valkyrie"], ["Knight"])
        _park_towers(battle, 0)
        _park_towers(battle, 1)
        battle._spawn(0, "Valkyrie", 9000, 12000, deploy_ms=0)
        front = _frozen(battle, 1, "Knight", 9000, 13200)
        behind = _frozen(battle, 1, "Skeleton", 9000, 11000)
        _step(battle, 60)
        self.assertLess(_hp(front), 1766)
        self.assertTrue(behind.dead)

    def test_wizard_splash_is_centred_on_its_target(self):
        """S2: a Wizard's splash lands around its target, not around the Wizard."""
        battle = _battle(["Wizard"], ["Knight"])
        _park_towers(battle, 1)
        battle._spawn(0, "Wizard", 9000, 9000, deploy_ms=0)
        target = _frozen(battle, 1, "Knight", 9000, 13500)
        beside_target = _frozen(battle, 1, "Skeleton", 9800, 13500)
        _step(battle, 60)
        self.assertLess(_hp(target), 1766)
        self.assertTrue(beside_target.dead)


# ---------------------------------------------------------------------------
# 11. Collision / mass
# ---------------------------------------------------------------------------

class CollisionTest(unittest.TestCase):
    def test_golem_shoves_a_light_friendly_body_out_of_its_path(self):
        """C1: a heavy troop is not stopped by a light body in its path; the light
        body is shoved aside (the body here is still deploying, so it stands
        still on the Golem's line)."""
        battle = _battle(["Golem", "Skeletons"])
        golem = _spawn(battle, 0, "Golem", 14500, 9000, deploy_ms=0)[0]
        skel = _spawn(battle, 0, "Skeleton", 14500, 10500, deploy_ms=20000)[0]
        sstart = (skel.entity.x, skel.entity.y)
        y0 = golem.entity.y
        _step(battle, 120)
        self.assertGreater(golem.entity.y - y0, 4000)
        self.assertGreater(_moved(skel, sstart), 1000)

    def test_overlap_separation_moves_the_lighter_body_more(self):
        """C2: two overlapping bodies separate in inverse proportion to mass
        (Golem 20 vs Skeleton 1)."""
        battle = _battle(["Knight"])
        golem = _spawn(battle, 0, "Golem", 9000, 9000, deploy_ms=0)[0]
        skel = _spawn(battle, 0, "Skeleton", 9100, 9000, deploy_ms=0)[0]
        g0, s0 = golem.entity.x, skel.entity.x
        _step(battle, 4)
        self.assertGreater(abs(skel.entity.x - s0), 3 * abs(golem.entity.x - g0))


if __name__ == "__main__":
    unittest.main()
