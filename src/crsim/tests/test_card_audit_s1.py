"""Card audit, slice 1 of 6: the first 25 ladder cards by display name.

Archer Queen, Archers, Arrows, Baby Dragon, Baby Goblins, Balloon, Bandit,
Barbarian Barrel, Barbarian Hut, Barbarian Launcher, Barbarians, Bats,
Battle Healer, Battle Ram, Berserker, Bomb Tower, Bomber, Boss Bandit, Bowler,
Cannon, Cannon Cart, Cannoneer, Clone, Dagger Duchess, Dark Prince.

Every expected value is the REAL game's (the development notes: the real game
is the benchmark), taken from the snapshot
src/crsim/data/real_game/real_game_stats.json (Fandom wiki card pages, the wiki
"Cards" tournament-level table and Version History, retrieved 2026-11-30) and,
where the wiki is silent or stale, the shipped client tables
src/crsim/data/tables/*.toml (which carry the 2026-10-05 balance change; see
docs/REAL_GAME_STATS.md "the data version gap is zero"). Each value's source is
in the development notes.

The engine side is measured, not read from rows, wherever that is practical:
a body is spawned, walked, made to hit a stunned target, killed, or a spell is
cast, and the hit points the target loses are counted. A test that fails
today is marked with ``_mismatch`` (an expectedFailure) whose reason names the
real and engine values, so the suite stays green and a fix flips it to an
unexpected success.

Level 11 is the tournament standard; level 16 values are the level-11 value
times the real multiplier ratio 409/256 (the rarity tables are unified on the
Common curve), so they are checked within 2 points.
"""

import inspect
import os
import statistics
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS

STUNNED = 10 ** 9
L16_RATIO = 409 / 256


def _mismatch(reason):
    """expectedFailure with the mismatch recorded as the test's reason."""
    def wrap(func):
        func.__doc__ = "real-game mismatch: " + reason
        func.mismatch_reason = reason
        return unittest.expectedFailure(func)
    return wrap


def _silence_towers(battle):
    """Crown towers neither shoot nor wake, so only the bodies under test deal damage."""
    for unit in battle.units:
        if unit.kind in ("king", "princess"):
            unit.hold_fire = True
            unit.activation_delay_ms = -1
            unit.target.targeting_component_active = False


def _new(battle, before):
    return [u for u in battle.units if u.id not in before]


def _spawn(battle, side, card, x, y, stunned=False, **kwargs):
    before = {u.id for u in battle.units}
    battle._spawn(side, card, x, y, **kwargs)
    units = _new(battle, before)
    if stunned:
        for unit in units:
            unit.stun_until_ms = STUNNED
    return units


def _battle(card, level=11):
    battle = Battle(decks=((card,) * 8, ("Knight",) * 8), levels=(level, level))
    _silence_towers(battle)
    return battle


def _played(card, level=11):
    """The bodies one play of ``card`` makes, after one tick."""
    battle = _battle(card, level)
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
    before = {u.id for u in battle.units}
    if not battle.play_card(0, card, 9000, 10000):
        return battle, []
    battle.step()
    return battle, _new(battle, before)


def _total(unit):
    return unit.hp.hit_points + (unit.hp.shield or 0)


def _duel(card, dist, target="Golem", ticks=200, x=9000, y=9500, min_hit=5):
    """``card`` (side 0) against a stunned ``target`` ``dist`` units up the arena.

    Returns [(tick, hit points lost)] for every drop of at least ``min_hit``
    (an Elixir Collector's lifetime decay is under 1 a tick).
    """
    battle = _battle(card)
    _spawn(battle, 0, card, x, y)
    victim = _spawn(battle, 1, target, x, y + dist, stunned=True, deploy_ms=0)[0]
    hits = []
    last = _total(victim)
    for _ in range(ticks):
        battle.step()
        now = _total(victim)
        if last - now >= min_hit:
            hits.append((battle.tick, last - now))
        last = now
    return hits


def _gaps_ms(hits):
    return [(b[0] - a[0]) * TICK_MS for a, b in zip(hits, hits[1:])]


def _walk_tiles_per_s(card):
    """Median distance per tick of a body walking up its own half, in tiles/s."""
    battle = _battle(card)
    unit = _spawn(battle, 0, card, 9000, 4500)[0]
    steps = []
    last = (unit.entity.x, unit.entity.y)
    for _ in range(60):
        battle.step()
        now = (unit.entity.x, unit.entity.y)
        d = ((now[0] - last[0]) ** 2 + (now[1] - last[1]) ** 2) ** 0.5
        if d:
            steps.append(d)
        last = now
    return statistics.median(steps) * (1000 // TICK_MS) / 1000.0


def _kill(card, victims=(), ticks=100, settle=25):
    """Plays ``card``, lets it deploy, kills it, and returns (battle, victims' losses)."""
    battle = _battle(card)
    mine = _spawn(battle, 0, card, 9000, 12000)
    targets = []
    for name, x, y in victims:
        targets += _spawn(battle, 1, name, x, y, stunned=True, deploy_ms=0)
    for _ in range(settle):
        battle.step()
    before = [_total(t) for t in targets]
    for unit in mine:
        unit.hp.shield = 0
        unit.hp.hit_points = 0
    for _ in range(ticks):
        battle.step()
    return battle, [b - _total(t) for b, t in zip(before, targets)]


def _cast(card, victims, x, y, ticks=120):
    """Casts ``card`` from side 0; returns (battle, {row: [losses in order]})."""
    battle = _battle(card)
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
    targets = []
    for name, vx, vy in victims:
        targets += _spawn(battle, 1, name, vx, vy, stunned=True, deploy_ms=0)
    tower = [u for u in battle.units if u.side == 1 and getattr(u, "slot", None) == "left"][0]
    targets.append(tower)
    last = [_total(t) for t in targets]
    losses = {}
    assert battle.play_card(0, card, x, y)
    for _ in range(ticks):
        battle.step()
        for i, t in enumerate(targets):
            now = _total(t)
            if now != last[i]:
                losses.setdefault(t.row, []).append(last[i] - now)
                last[i] = now
    return battle, losses


def _l16(value11):
    return value11 * L16_RATIO


class _CardCase(unittest.TestCase):
    """Shared assertions for one troop or building card."""

    def assertBody(self, card, row, count, hp11, speed=None, air=False):
        battle, units = _played(card)
        self.assertEqual([u.row for u in units], [row] * count)
        self.assertEqual({u.hp.hit_points for u in units}, {hp11})
        if speed is not None:
            self.assertEqual({u.speed_config.speed for u in units}, {speed})
        self.assertEqual({u.entity.air for u in units}, {air})

    def assertHp16(self, card, hp11):
        _, units = _played(card, level=16)
        self.assertTrue(units)
        self.assertLessEqual(abs(units[0].hp.hit_points - _l16(hp11)), 2,
                             (units[0].hp.hit_points, _l16(hp11)))

    def assertTargets(self, card, air, ground, buildings_only=False):
        _, units = _played(card)
        config = units[0].config
        self.assertEqual((bool(config.attacks_air), bool(config.attacks_ground),
                          bool(config.target_only_buildings)),
                         (air, ground, buildings_only))

    def assertRanges(self, card, attack_range, sight=None):
        _, units = _played(card)
        self.assertEqual(units[0].config.range, attack_range)
        if sight is not None:
            self.assertEqual(units[0].config.sight_range, sight)

    def assertDeploy(self, card, deploy_ms):
        # The first tick has already spent 50 ms of the countdown.
        _, units = _played(card)
        self.assertEqual(units[0].deploy_countdown + TICK_MS, deploy_ms)

    def assertFirstHit(self, card, first_hit_ms):
        # The engine's first hit after acquiring a target: hit_speed - load_time
        # (the wiki's "First Hit Speed" column uses the same convention).
        _, units = _played(card)
        config = units[0].config
        self.assertEqual(config.hit_speed - config.load_time, first_hit_ms)

    def assertCost(self, card, cost):
        battle = _battle(card)
        self.assertEqual(battle._cost(card), cost)

    def assertHits(self, card, dist, damage, hit_speed_ms, target="Golem", ticks=200):
        hits = _duel(card, dist, target=target, ticks=ticks)
        self.assertGreaterEqual(len(hits), 3, hits)
        self.assertEqual({d for _, d in hits[1:3]}, {damage}, hits[:4])
        self.assertEqual(set(_gaps_ms(hits)[1:3]), {hit_speed_ms}, hits[:4])

    def assertWalk(self, card, tier):
        # The engine spends ``speed`` units a 50 ms tick, i.e. tier / 50 tiles/s
        # (Medium 60 -> 1.2 tiles/s). That is the real game's conversion too
        # (docs/SPEED_UNIT.md: the recorded traces move each row its tier per
        # 50 ms frame), so this pins the real tiles/s.
        self.assertAlmostEqual(_walk_tiles_per_s(card), tier / 50.0, delta=0.03)


# --- troops ----------------------------------------------------------------


class ArcherQueenTest(_CardCase):
    card = "ArcherQueen"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "ArcherQueen", 1, 1000, speed=60)
        self.assertCost(self.card, 5)

    def test_hp_level16(self):
        self.assertHp16(self.card, 1000)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=True, ground=True)
        self.assertRanges(self.card, 5000)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 300)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 3000, 232, 1200)

    def test_walk_speed_medium(self):
        self.assertWalk(self.card, 60)

    def test_cloaking_cape_activates(self):
        battle = _battle(self.card)
        queen = _spawn(battle, 0, self.card, 9000, 10000)[0]
        for _ in range(25):
            battle.step()
        self.assertTrue(battle.activate_ability(queen.id))


class ArchersTest(_CardCase):
    card = "Archers"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "Archer", 2, 304, speed=60)
        self.assertCost(self.card, 3)

    def test_hp_level16(self):
        self.assertHp16(self.card, 304)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=True, ground=True)
        self.assertRanges(self.card, 5000)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 500)

    def test_damage_and_hit_speed(self):
        self.assertHits("Archer", 3000, 112, 900)

    def test_walk_speed_medium(self):
        self.assertWalk("Archer", 60)


class BabyDragonTest(_CardCase):
    card = "BabyDragon"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "BabyDragon", 1, 1152, speed=90, air=True)
        self.assertCost(self.card, 4)

    def test_hp_level16(self):
        self.assertHp16(self.card, 1152)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=True, ground=True)
        self.assertRanges(self.card, 3500)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 300)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 2500, 168, 1500)

    def test_splash_radius(self):
        self.assertEqual(PROJECTILES["BabyDragonProjectile"]["radius"], 1500)

    def test_walk_speed_fast(self):
        self.assertWalk(self.card, 90)


class BalloonTest(_CardCase):
    card = "Balloon"

    @_mismatch("level-11 hit points: real 1679 (wiki card page and Cards table), "
               "engine 1676 (shipped table 655 x 2.56; low confidence, 3 points)")
    def test_body_hp(self):
        self.assertBody(self.card, "Balloon", 1, 1679, speed=60, air=True)

    def test_cost_targets_range_deploy_first_hit(self):
        self.assertCost(self.card, 5)
        self.assertTargets(self.card, air=False, ground=True, buildings_only=True)
        self.assertRanges(self.card, 100)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 200)

    def test_full_damage_and_hit_speed_on_a_crown_tower(self):
        # A troop's hit takes no crown-tower reduction: 640 a drop, every 2 s.
        battle = _battle(self.card)
        _spawn(battle, 0, self.card, 3500, 22000)
        tower = [u for u in battle.units if u.side == 1 and getattr(u, "slot", None) == "left"][0]
        hits = []
        last = tower.hp.hit_points
        for _ in range(200):
            battle.step()
            if tower.hp.hit_points < last:
                hits.append((battle.tick, last - tower.hp.hit_points))
            last = tower.hp.hit_points
        self.assertGreaterEqual(len(hits), 3, hits)
        self.assertEqual({d for _, d in hits[:3]}, {640})
        self.assertEqual(set(_gaps_ms(hits)[:2]), {2000})

    def test_death_bomb_damage(self):
        _, losses = _kill(self.card, victims=[("Golem", 9000, 12500)], ticks=80)
        self.assertEqual(losses, [240])

    def test_death_bomb_waits_its_deploy_time(self):
        # The bomb is a 3 s deploying body (wiki "Deploy Time 3 sec"): nothing
        # is lost 2.5 s after the death, the blast has landed by 3.5 s.
        _, early = _kill(self.card, victims=[("Golem", 9000, 12500)], ticks=50)
        _, late = _kill(self.card, victims=[("Golem", 9000, 12500)], ticks=70)
        self.assertEqual(early, [0])
        self.assertGreater(late[0], 0)

    def test_walk_speed_medium(self):
        self.assertWalk(self.card, 60)


class BanditTest(_CardCase):
    card = "Bandit"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "Assassin", 1, 906, speed=90)
        self.assertCost(self.card, 3)

    def test_hp_level16(self):
        self.assertHp16(self.card, 906)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 750)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 400)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 2000, 194, 1000)

    def test_dash_range(self):
        row = CARDS["Assassin"]
        self.assertEqual((row["dash_min_range"], row["dash_max_range"]), (3500, 6000))

    def test_dash_damage(self):
        # The display name dashes too since targeting reads the resolved row
        # (troop-mech-c; it used to find no dash columns under "Bandit").
        hits = _duel(self.card, 5000, ticks=80)
        self.assertEqual(hits[0][1], 389, hits[:3])

    def test_walk_speed_fast(self):
        self.assertWalk(self.card, 90)


class BarbariansTest(_CardCase):
    card = "Barbarians"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "Barbarian", 5, 716, speed=60)
        self.assertCost(self.card, 5)

    def test_hp_level16(self):
        self.assertHp16(self.card, 716)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 700)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 400)

    def test_damage_and_hit_speed(self):
        self.assertHits("Barbarian", 2000, 192, 1400)

    def test_walk_speed_medium(self):
        self.assertWalk("Barbarian", 60)


class BatsTest(_CardCase):
    card = "Bats"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "Bat", 5, 81, speed=120, air=True)
        self.assertCost(self.card, 2)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=True, ground=True)
        self.assertRanges(self.card, 1200)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 600)

    def test_damage_and_hit_speed(self):
        # The Cards table's 1.2 s (the card page still shows 1.3 s).
        self.assertHits("Bat", 2000, 81, 1200)

    def test_walk_speed_very_fast(self):
        self.assertWalk("Bat", 120)


class BattleHealerTest(_CardCase):
    card = "BattleHealer"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "BattleHealer", 1, 1920, speed=60)
        self.assertCost(self.card, 4)

    def test_hp_level16(self):
        self.assertHp16(self.card, 1920)

    def test_targets_range_deploy(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 1600)
        self.assertDeploy(self.card, 1000)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 2500, 268, 2000)

    def test_walk_speed_medium(self):
        self.assertWalk(self.card, 60)

    def _heals(self, with_enemy):
        battle = _battle(self.card)
        knight = _spawn(battle, 0, "Knight", 9400, 12000, stunned=True, deploy_ms=0)[0]
        knight.hp.hit_points = 500
        if with_enemy:
            _spawn(battle, 1, "Golem", 9000, 14500, stunned=True, deploy_ms=0)
        _spawn(battle, 0, self.card, 9000, 12000)
        heals = []
        last = knight.hp.hit_points
        for _ in range(60):
            battle.step()
            if knight.hp.hit_points > last:
                heals.append(knight.hp.hit_points - last)
            last = knight.hp.hit_points
        return heals

    def test_heal_on_hit(self):
        heals = self._heals(with_enemy=True)
        # The first four are the deploy heal (test_spawn_heal); the hit's come next.
        self.assertEqual(heals[4:8], [25, 25, 25, 25])

    def test_spawn_heal(self):
        heals = self._heals(with_enemy=False)
        self.assertEqual(sum(heals), 200)


class BattleRamTest(_CardCase):
    card = "BattleRam"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "BattleRam", 1, 967, speed=60)
        self.assertCost(self.card, 4)

    def test_hp_level16(self):
        self.assertHp16(self.card, 967)

    def test_targets_range_sight_deploy(self):
        self.assertTargets(self.card, air=False, ground=True, buildings_only=True)
        # Sight 6.5 tiles since the 2026-10-05 balance change.
        self.assertRanges(self.card, 500, sight=6500)
        self.assertDeploy(self.card, 1000)

    def test_ram_hit_damage(self):
        _, units = _played(self.card)
        self.assertEqual(units[0].damage, 286)

    def test_charge_damage(self):
        # Charged into an enemy crown tower (a troop's hit is not reduced there).
        battle = _battle(self.card)
        _spawn(battle, 0, self.card, 3500, 17500)
        tower = [u for u in battle.units if u.side == 1 and getattr(u, "slot", None) == "left"][0]
        before = tower.hp.hit_points
        for _ in range(200):
            battle.step()
            if tower.hp.hit_points < before:
                break
        self.assertEqual(before - tower.hp.hit_points, 573)

    def test_two_barbarians_on_death(self):
        battle, _ = _kill(self.card, ticks=30)
        barbarians = [u for u in battle.units if u.row == "Barbarian" and u.side == 0]
        self.assertEqual(len(barbarians), 2)
        self.assertEqual({u.hp.hit_points for u in barbarians}, {716})

    def test_walk_speed_medium(self):
        self.assertWalk(self.card, 60)


class BerserkerTest(_CardCase):
    card = "Berserker"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "Berserker", 1, 896, speed=90)
        self.assertCost(self.card, 2)

    def test_hp_level16(self):
        self.assertHp16(self.card, 896)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 800)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 200)

    # Was a mismatch (no damage column); fixed 2026-12-01: the generator takes the
    # Damage of the row's uniform AttackSequenceList.
    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 2000, 102, 600)

    def test_walk_speed_fast(self):
        self.assertWalk(self.card, 90)


class BomberTest(_CardCase):
    card = "Bomber"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "Bomber", 1, 304, speed=60)
        self.assertCost(self.card, 2)

    def test_hp_level16(self):
        self.assertHp16(self.card, 304)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 4500)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 200)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 3000, 212, 1800)

    def test_splash_radius(self):
        self.assertEqual(PROJECTILES["BombSkeletonProjectile"]["radius"], 1500)

    def test_walk_speed_medium(self):
        self.assertWalk(self.card, 60)


class BossBanditTest(_CardCase):
    card = "BossBandit"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "BossBandit", 1, 2624, speed=90)
        self.assertCost(self.card, 6)

    def test_hp_level16(self):
        self.assertHp16(self.card, 2624)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 800)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 400)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 2000, 245, 1100)

    # Was a real-game mismatch (no dash: the generated BossBandit row had no
    # dash columns); fixed by the shipped DashMinRange/MaxRange/Cooldown
    # (troop-mech-c). Wiki: 491 dash damage over 3.5-6 tiles.
    def test_dash_damage(self):
        hits = _duel(self.card, 5000, ticks=160)
        self.assertEqual(hits[0][1], 491, hits[:3])

    def test_getaway_grenade_activates(self):
        battle = _battle(self.card)
        boss = _spawn(battle, 0, self.card, 9000, 10000)[0]
        for _ in range(25):
            battle.step()
        self.assertTrue(battle.activate_ability(boss.id))

    def test_walk_speed_fast(self):
        self.assertWalk(self.card, 90)


class BowlerTest(_CardCase):
    card = "Bowler"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "Bowler", 1, 2081, speed=45)
        self.assertCost(self.card, 5)

    def test_hp_level16(self):
        self.assertHp16(self.card, 2081)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 4000)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 500)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 3500, 289, 2500, ticks=220)

    def test_boulder_range_and_width(self):
        row = PROJECTILES["BowlerProjectile"]
        # Projectile range 7 tiles, width 3.6 tiles (radius 1.8), speed 170.
        self.assertEqual((row["projectile_range"], row["radius"], row["speed"]),
                         (7000, 1800, 170))

    def test_walk_speed_slow(self):
        self.assertWalk(self.card, 45)


class CannonCartTest(_CardCase):
    card = "CannonCart"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "MovingCannon", 1, 1809, speed=60)
        self.assertCost(self.card, 5)

    def test_hp_level16(self):
        self.assertHp16(self.card, 1809)

    def test_targets_range_deploy_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 5500)
        self.assertDeploy(self.card, 1000)
        self.assertFirstHit(self.card, 500)

    @_mismatch("damage: real 212 (wiki card page and Cards table), engine 202 "
               "(shipped MovingCannonProjectile 79 at level 11; low confidence)")
    def test_damage_and_hit_speed(self):
        self.assertHits("MovingCannon", 4000, 212, 900)

    def test_hit_speed(self):
        hits = _duel("MovingCannon", 4000)
        self.assertEqual(set(_gaps_ms(hits)[1:3]), {900})

    def test_breaks_into_a_stationary_cannon_at_half_its_hit_points(self):
        # cannon_cart.toml MovingCannon_trigger_at_health [50]; the wiki: "Activation 50%,
        # Lifetime 15 sec" (LifeTime 30000 on the full maximum, from half of it). It used
        # to come back with full hit points when the cart died.
        from crsim.battle import Battle
        battle = Battle(decks=(("MovingCannon",) * 8, ("Knight",) * 8))
        battle._spawn(0, "MovingCannon", 9000, 8000, deploy_ms=0)

        def bodies():
            return [u for u in battle.units
                    if u.side == 0 and u.kind not in ("king", "princess")]
        cart = bodies()[0]
        cart.hp.hit_points = cart.hp.maximum // 2 + 1
        battle.step()
        self.assertEqual([u.row for u in bodies()], ["MovingCannon"])
        cart.hp.hit_points = half = cart.hp.maximum // 2
        battle.step()
        battle.step()
        self.assertEqual([u.row for u in bodies()], ["BrokenCannon"])
        broken = bodies()[0]
        self.assertEqual(broken.speed_config.speed, 0)
        self.assertLessEqual(broken.hp.hit_points, half)
        for life in range(1, 400):
            battle.step()
            if not bodies():
                break
        self.assertAlmostEqual(life, 300, delta=3)

    def test_the_goblin_demolisher_turns_into_the_running_bomb(self):
        # goblin_demolisher.toml GoblinDemolisher_trigger_at_health [50], 100 ms later the
        # kamikaze form: speed 120, buildings only, its hit the 158-base death projectile.
        from crsim.battle import Battle
        battle = Battle(decks=(("GoblinDemolisher",) * 8, ("Knight",) * 8))
        battle._spawn(0, "GoblinDemolisher", 3500, 20000, deploy_ms=0)
        body = battle.units[-1]
        tower = next(u for u in battle.units if u.side == 1 and u.kind == "princess"
                     and u.entity.x < 9000)
        body.hp.hit_points = half = body.hp.maximum // 2
        for _ in range(4):
            battle.step()
        form = next(u for u in battle.units if u.row == "GoblinDemolisher_kamikaze_form")
        self.assertEqual(form.speed_config.speed, 120)
        self.assertLessEqual(form.hp.hit_points, half)
        full = tower.hp.hit_points
        for _ in range(120):
            battle.step()
        self.assertEqual(full - tower.hp.hit_points, 404)

    def test_a_killed_cart_leaves_nothing(self):
        battle, _ = _kill("MovingCannon", ticks=30)
        self.assertEqual([u for u in battle.units
                          if u.side == 0 and u.kind not in ("king", "princess")], [])

    def test_walk_speed_medium(self):
        self.assertWalk("MovingCannon", 60)


class DarkPrinceTest(_CardCase):
    card = "DarkPrince"

    def test_body_cost_count_hp(self):
        self.assertBody(self.card, "DarkPrince", 1, 1200, speed=60)
        self.assertCost(self.card, 4)

    def test_hp_level16(self):
        self.assertHp16(self.card, 1200)

    def test_shield(self):
        _, units = _played(self.card)
        self.assertEqual(units[0].hp.shield, 240)

    def test_targets_range_deploy_splash(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 1200)
        self.assertDeploy(self.card, 1000)
        _, units = _played(self.card)
        self.assertEqual(units[0].area_radius, 1100)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 1800, 266, 1400)

    def test_charge_damage(self):
        battle = _battle(self.card)
        _spawn(battle, 0, self.card, 9000, 8000)
        golem = _spawn(battle, 1, "Golem", 9000, 17000, stunned=True, deploy_ms=0)[0]
        first = None
        last = _total(golem)
        for _ in range(200):
            battle.step()
            if _total(golem) < last and first is None:
                first = last - _total(golem)
            last = _total(golem)
        self.assertEqual(first, 532)

    # Was a real-game mismatch (2023 row charge_range 350 = 3.5 tiles); fixed
    # with the shipped ChargeRange 300 = wiki 3 tiles (troop-mech-c).
    def test_charge_range(self):
        self.assertEqual(CARDS["DarkPrince"]["charge_range"], 300)

    def test_walk_speed_medium(self):
        self.assertWalk(self.card, 60)


# --- buildings ---------------------------------------------------------------


class BarbarianHutTest(_CardCase):
    card = "BarbarianHut"

    def test_body_cost_hp_lifetime_deploy(self):
        battle, units = _played(self.card)
        self.assertEqual([u.row for u in units], ["BarbarianHut"])
        self.assertEqual(units[0].hp.hit_points, 1164)
        self.assertEqual(units[0].life_time, 30000)
        self.assertCost(self.card, 6)
        self.assertDeploy(self.card, 1000)

    def test_three_barbarians_every_15_s_and_one_on_death(self):
        battle = _battle(self.card)
        _spawn(battle, 0, self.card, 9000, 9000)
        seen = set()
        made = []
        for _ in range(700):
            battle.step()
            for unit in battle.units:
                if unit.row == "Barbarian" and unit.id not in seen:
                    seen.add(unit.id)
                    made.append(battle.tick)
        # Waves of three, 15 s (300 ticks) apart, then one when the 30 s life
        # ends. The wave's first body lands on the tick grid, so allow one tick.
        self.assertEqual(len(made), 8, made)
        self.assertAlmostEqual(made[3] - made[0], 300, delta=1)
        self.assertAlmostEqual(made[6] - made[3], 300, delta=1)


class BarbarianLauncherTest(_CardCase):
    card = "BarbarianLauncher"

    def test_cost_deploy_lifetime_range(self):
        battle, units = _played(self.card)
        self.assertEqual([u.row for u in units], ["BarbarianLauncher"])
        self.assertEqual(units[0].life_time, 30000)
        self.assertCost(self.card, 5)
        self.assertDeploy(self.card, 3500)
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 11500)
        self.assertEqual(units[0].config.minimum_range, 3500)
        self.assertFirstHit(self.card, 1000)

    def test_fires_every_3_s(self):
        battle = _battle(self.card)
        _spawn(battle, 0, self.card, 9000, 8000)
        _spawn(battle, 1, "Golem", 9000, 16000, stunned=True, deploy_ms=0)
        fired = []
        seen = set()
        for _ in range(300):
            battle.step()
            for p in battle.projectiles:
                if p.id not in seen:
                    seen.add(p.id)
                    fired.append(battle.tick)
        self.assertGreaterEqual(len(fired), 3)
        self.assertEqual({(b - a) * TICK_MS for a, b in zip(fired, fired[1:])}, {3000})

    def test_splash_radius(self):
        self.assertEqual(PROJECTILES["BarbarianLauncherProjectile"]["radius"], 2000)

    def test_shot_lands_a_barbarian(self):
        battle = _battle(self.card)
        _spawn(battle, 0, self.card, 9000, 8000)
        _spawn(battle, 1, "Golem", 9000, 16000, stunned=True, deploy_ms=0)
        for _ in range(200):
            battle.step()
        self.assertTrue([u for u in battle.units if u.row == "Barbarian" and u.side == 0])


class BombTowerTest(_CardCase):
    card = "BombTower"

    def test_body_cost_hp_lifetime_deploy(self):
        _, units = _played(self.card)
        self.assertEqual([u.row for u in units], ["BombTower"])
        self.assertEqual(units[0].hp.hit_points, 1356)
        self.assertEqual(units[0].life_time, 30000)
        self.assertCost(self.card, 4)
        self.assertDeploy(self.card, 1000)

    def test_hp_level16(self):
        self.assertHp16(self.card, 1356)

    def test_targets_range_first_hit(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 6000)
        self.assertFirstHit(self.card, 500)

    def test_damage_and_hit_speed(self):
        self.assertHits(self.card, 5000, 222, 1800)

    def test_splash_radius(self):
        self.assertEqual(PROJECTILES["BombTowerProjectile"]["radius"], 1500)

    def test_death_bomb_damage(self):
        _, losses = _kill(self.card, victims=[("Golem", 9000, 12500)], ticks=80, settle=10)
        self.assertEqual(losses, [222])


class CannonTest(_CardCase):
    card = "Cannon"

    def test_body_cost_hp_lifetime_deploy(self):
        _, units = _played(self.card)
        self.assertEqual([u.row for u in units], ["Cannon"])
        self.assertEqual(units[0].hp.hit_points, 824)
        self.assertEqual(units[0].life_time, 30000)
        self.assertCost(self.card, 3)
        self.assertDeploy(self.card, 1000)

    def test_hp_level16(self):
        self.assertHp16(self.card, 824)

    def test_targets_range(self):
        self.assertTargets(self.card, air=False, ground=True)
        self.assertRanges(self.card, 5500)

    def test_damage(self):
        hits = _duel(self.card, 4000)
        self.assertEqual({d for _, d in hits[:3]}, {212})

    def test_hit_speed(self):
        hits = _duel(self.card, 4000)
        self.assertEqual(set(_gaps_ms(hits)[1:3]), {1000})


# --- spells --------------------------------------------------------------------


class ArrowsTest(_CardCase):
    card = "Arrows"

    def test_cost_radius_waves(self):
        self.assertCost(self.card, 3)
        self.assertEqual((SPELLS["Arrows"]["radius"], SPELLS["Arrows"]["waves"]), (3500, 3))

    def test_damage_three_waves_of_122(self):
        _, losses = _cast(self.card, [("Golem", 3500, 23500)], 3500, 24500)
        self.assertEqual(sum(losses["Golem"]), 3 * 122)

    def test_crown_tower_damage(self):
        _, losses = _cast(self.card, [("Golem", 3500, 23500)], 3500, 24500)
        self.assertEqual(sum(losses["PrincessTower"]), 75)


class BarbarianBarrelTest(_CardCase):
    card = "BarbLog"

    def test_cost_range_width(self):
        self.assertCost(self.card, 2)
        row = PROJECTILES["BarbLogProjectileRolling"]
        # Rolls 4.5 tiles, 2.6 tiles wide.
        self.assertEqual((row["range"], row["projectile_radius"]), (4500, 1300))

    def test_damage(self):
        _, losses = _cast(self.card, [("Golem", 9000, 13000)], 9000, 10500, ticks=60)
        # The roll's 215 (real, shipped 84); since main's impact spawn the
        # released Barbarian (192 at level 11) lands its first swing on the Golem
        # inside the window too.
        self.assertEqual(losses["Golem"], [215, 192])

    def test_barbarian_at_the_end(self):
        battle, _ = _cast(self.card, [], 3500, 8000, ticks=100)
        self.assertEqual(len([u for u in battle.units if u.row == "Barbarian"]), 1)


class CloneTest(_CardCase):
    card = "Clone"

    def test_cost_radius(self):
        self.assertCost(self.card, 3)
        self.assertEqual(SPELLS["Clone"]["radius"], 3000)

    def _clone(self, troop):
        battle = Battle(decks=((self.card,) * 8, ("Knight",) * 8))
        _silence_towers(battle)
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, self.card)
        _spawn(battle, 0, troop, 9000, 10000)
        for _ in range(25):
            battle.step()
        self.assertTrue(battle.play_card(0, self.card, 9000, 10000))
        for _ in range(10):
            battle.step()
        return [u for u in battle.units if u.is_clone]

    def test_clone_has_1_hit_point(self):
        clones = self._clone("Knight")
        self.assertEqual([(u.row, u.hp.hit_points) for u in clones], [("Knight", 1)])

    def test_clone_shield_is_1(self):
        # Clone Shield Hitpoints 1 (wiki).
        clones = self._clone("DarkPrince")
        self.assertEqual([(u.hp.hit_points, u.hp.shield) for u in clones], [(1, 1)])


# --- tower troops ------------------------------------------------------------------


def _tower_troop_parameter():
    return [name for name in inspect.signature(Battle.__init__).parameters
            if "tower" in name.lower() or "support" in name.lower()]


class TowerTroopsTest(unittest.TestCase):
    """Cannoneer, Dagger Duchess and Baby Goblins are tower troops, picked per side."""

    def test_cannoneer_row(self):
        row = CARDS["Cannoneer"]
        # 2.2 s hit speed, 0.8 s first hit, 7.5 tiles, air and ground.
        self.assertEqual((row["hit_speed"], row["hit_speed"] - row["load_time"], row["range"],
                          row["attacks_air"], row["attacks_ground"]),
                         (2200, 800, 7500, True, True))

    def test_dagger_duchess_row(self):
        row = CARDS["DaggerDuchess"]
        # 0.5 s hit speed between daggers, 7.5 tiles, air and ground.
        self.assertEqual((row["hit_speed"], row["range"], row["attacks_air"],
                          row["attacks_ground"]), (500, 7500, True, True))

    def test_battle_accepts_a_tower_troop(self):
        # Tower troops are selectable per side (tower_troops.py, CONTENT_PLAN §3.1.1).
        self.assertTrue(_tower_troop_parameter())
        battle = Battle(tower_troops=("King_CannonTowers", "King_KnifeTowers"))
        slots = sorted((u.side, u.card) for u in battle.units if u.kind == "princess")
        self.assertEqual(slots, [(0, "Cannoneer"), (0, "Cannoneer"),
                                 (1, "DaggerDuchess"), (1, "DaggerDuchess")])

    @_mismatch("Baby Goblins tower troop (0.8 s, 7.5 tiles, air and ground) has no engine "
               "row: card cost 99 and no tower row")
    def test_baby_goblins_tower_troop_exists(self):
        self.assertTrue(any(name in CARDS for name in ("BabyGoblins", "TowerBabyGoblins",
                                                      "King_BabyGoblinTowers")))


if __name__ == "__main__":
    unittest.main()
