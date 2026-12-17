# Card audit, slice 3 of 6 : the real game against crsim.
#
# Slice: the 145 cards of src/crsim/data/real_game/real_game_stats.json sorted by
# display name, split 25/24/24/24/24/24; slice 3 is sorted index 49..72, Goblin
# Drill .. Little Prince (24 cards).
#
# Every test states one real-game fact and measures the engine through its public
# API (Battle, play_card, _spawn, step, units). A fact the engine gets wrong today
# is marked with @_mismatch("real-game mismatch: ...") (unittest.expectedFailure)
# so the suite stays green; when an owner fixes it, the test turns into an
# "unexpected success" and the marker comes off. the development notes has the
# per-card table (fact / real / source / engine / verdict).
#
# Real values: docs/REAL_GAME_STATS.md snapshot (src/crsim/data/real_game/
# real_game_stats.json, retrieved 2026-11-30): Fandom wiki Cards tables (level 11),
# card pages, Version History (VH) for balance changes newer than the pages. Where
# the wiki disagrees with the current shipped client table (src/crsim/data/tables,
# which already contains the 2026-10-05 balance change), the shipped table is used
# and the test says so.
#
# Measurement conventions:
# * level 11 everywhere (Battle default); one tick is 50 ms;
# * a "dummy" is an enemy body made with _spawn(deploy_ms=60000): it stays in its
#   deploy state, does not move or attack, and is still a target. Dummies stand at
#   y >= 14000, out of reach of both of side 0's princess towers;
# * damage is the per-tick loss of hit points plus shield on the victim.

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle

TICK_MS = 50
DUMMY_DEPLOY_MS = 60000


def _mismatch(reason):
    """expectedFailure with the mismatch written next to it."""
    def wrap(test):
        test.__doc__ = ((test.__doc__ or "") + "\n" + reason).strip()
        test.mismatch_reason = reason
        return unittest.expectedFailure(test)
    return wrap


def _battle(card, enemy="Knight"):
    return Battle(decks=((card,) * 8, (enemy,) * 8))


def _ids(battle):
    return {u.id for u in battle.units}


def _play(battle, card, x, y, side=0):
    """Plays a card with unlimited elixir and steps once; returns the new bodies."""
    before = _ids(battle)
    battle.sides[side].elixir = 100000
    if not battle.play_card(side, card, x, y):
        raise AssertionError("play_card(%r) refused at (%d, %d)" % (card, x, y))
    battle.step()
    return [u for u in battle.units if u.id not in before]


def _spawn(battle, side, card, x, y, deploy_ms=None):
    before = _ids(battle)
    battle._spawn(side, card, x, y, deploy_ms=deploy_ms)
    return [u for u in battle.units if u.id not in before]


def _dummy(battle, card, x, y):
    return _spawn(battle, 1, card, x, y, deploy_ms=DUMMY_DEPLOY_MS)


def _life(unit):
    if unit.hp is None or unit.dead:
        return 0
    return unit.hp.hit_points + (getattr(unit.hp, "shield", 0) or 0)


def _losses(battle, victims, ms):
    """[(time_ms, victim id, loss)] for every tick a victim lost life."""
    last = {v.id: _life(v) for v in victims}
    out = []
    for _ in range(ms // TICK_MS):
        battle.step()
        for v in victims:
            now = _life(v)
            if now < last[v.id]:
                out.append((battle.time_ms, v.id, last[v.id] - now))
            last[v.id] = now
    return out


def _first_hit_stun(battle, victim, ms):
    """(damage, stun length) of the first hit on the victim.

    A hit lands inside a step whose clock reads one tick less than ``time_ms`` after
    the step (Battle.step advances time_ms last), and the stun is stamped from that
    clock, so the length is ``stun_until_ms - (time_ms - TICK_MS)``.
    """
    before = _life(victim)
    for _ in range(ms // TICK_MS):
        battle.step()
        if _life(victim) < before:
            return before - _life(victim), victim.stun_until_ms - (battle.time_ms - TICK_MS)
    raise AssertionError("no hit within %d ms" % ms)


def _tower(battle, side, slot):
    for unit in battle.units:
        if unit.side == side and getattr(unit, "slot", None) == slot:
            return unit
    raise AssertionError("no tower %s for side %d" % (slot, side))


def _troops(battle, side, row=None):
    return [u for u in battle.units
            if u.side == side and u.kind not in ("king", "princess") and not u.dead
            and (row is None or u.row == row)]


def _bodies(card):
    """The bodies one play of the card makes at (9000, 12000)."""
    battle = _battle(card)
    return _play(battle, card, 9000, 12000)


def _hit_damage(card, dummy="Golem", distance=1500, ms=6000):
    """Damage values the card's bodies deal to a stationary dummy, in time order."""
    battle = _battle(card)
    _play(battle, card, 9000, 14000 - distance)
    victims = _dummy(battle, dummy, 9000, 14000)
    return [loss for _, _, loss in _losses(battle, victims, ms)]


def _first_hit_after_deploy(card, distance=1500):
    """ms from the end of the deploy time to the first damage on an in-range dummy."""
    battle = _battle(card)
    t0 = battle.time_ms
    bodies = _play(battle, card, 9000, 14000 - distance)
    deploy = bodies[0].deploy_countdown + TICK_MS
    victims = _dummy(battle, "Golem", 9000, 14000)
    hits = _losses(battle, victims, 4000)
    return hits[0][0] - t0 - deploy


def _kill_and_measure(card, ms=2500):
    """Our card (1 HP) is killed by an enemy Musketeer; a Golem dummy stands 1.3 tiles away.

    Returns (battle, our body, dummy, losses on the dummy).
    """
    battle = _battle(card)
    body = _spawn(battle, 0, card, 9000, 12000, deploy_ms=0)[0]
    body.hp.hit_points = 1
    dummy = _dummy(battle, "Golem", 9000, 13300)[0]
    _spawn(battle, 1, "Musketeer", 9000, 15500, deploy_ms=0)
    losses = _losses(battle, [dummy], ms)
    return battle, body, dummy, losses


def _cost(card):
    return _battle(card)._cost(card)


def _attack_intervals(hits):
    times = [t for t, _, _ in hits]
    return [b - a for a, b in zip(times, times[1:])]


# ---------------------------------------------------------------------------
# Goblin Drill (Epic building, 4 elixir)
# ---------------------------------------------------------------------------

class GoblinDrillAudit(unittest.TestCase):
    """Real: digs to any point of the arena, surfaces as a 1313 HP building (wiki Cards
    table) that lives 10 s, deals 84 on surfacing (0 to crown
    towers since the 4 Aug 2026 balance change; was 26), spawns a Goblin every
    3 s and 2 on death. Engine: play_card makes a GoblinDrillDig body (2560 HP) that
    never surfaces."""

    def test_cost(self):
        self.assertEqual(_cost("GoblinDrill"), 4)

    # Was a MISMATCH (play_card refused on the enemy side); fixed on main by the
    # deploy mask (Goblin Drill may drop anywhere). The landing-row check keeps it
    # from passing via an enemy-half drop being pulled back to our side.
    def test_deploys_on_the_enemy_side(self):
        battle = _battle("GoblinDrill")
        battle.sides[0].elixir = 100000
        self.assertTrue(battle.play_card(0, "GoblinDrill", 9000, 22000))
        for _ in range(5):
            battle.step()
        drills = (_troops(battle, 0, "GoblinDrillDig")
                  + _troops(battle, 0, "GoblinDrill"))
        self.assertTrue(drills)
        # The dig now tunnels from its King (real game), so its destination,
        # not where it is after 5 ticks, is the drop point.
        drill = drills[0]
        y = drill.movement.explicit_y if drill.underground else drill.entity.y
        self.assertGreater(y, 17000, "drill pulled back to our half")

    def test_surfaces_as_a_1313_hp_building(self):
        battle = _battle("GoblinDrill")
        _play(battle, "GoblinDrill", 9000, 12000)
        for _ in range(3000 // TICK_MS):
            battle.step()
        drills = _troops(battle, 0, "GoblinDrill")
        self.assertEqual([d.hp.maximum for d in drills], [1313])

    def test_the_surfacing_hit_deals_no_crown_tower_damage(self):
        # Supercell balance notes, 4 Aug 2026: Goblin Drill "Tower Spawn Damage Removed".
        # The surfacing area (radius 2000) next to side 1's left princess tower
        # (3500, 25500) hurts a troop (84 at level 11) but no longer the tower (it was 8,
        # 20 at level 11, in the shipped 16.635.8 row).
        battle = _battle("GoblinDrill")
        tower = next(u for u in battle.units
                     if u.kind == "princess" and u.side == 1 and u.entity.x == 3500)
        (knight,) = _dummy(battle, "Knight", 4000, 23000)
        _play(battle, "GoblinDrill", 3500, 23500)
        # The dig tunnels from the King, so surfacing at the enemy tower takes a while.
        for _ in range(15000 // TICK_MS):
            battle.step()
            if _troops(battle, 0, "GoblinDrill"):
                break
        self.assertTrue(_troops(battle, 0, "GoblinDrill"), "the drill never surfaced")
        self.assertEqual(knight.hp.maximum - knight.hp.hit_points, 84)
        self.assertEqual(tower.hp.maximum - tower.hp.hit_points, 0)

    @_mismatch("real-game mismatch: the drill spawns a Goblin every 3 s, "
               "real >= 2 Goblins within 6 s vs engine 0")
    def test_spawns_goblins(self):
        battle = _battle("GoblinDrill")
        _play(battle, "GoblinDrill", 9000, 12000)
        for _ in range(6000 // TICK_MS):
            battle.step()
        self.assertGreaterEqual(len(_troops(battle, 0, "Goblin")), 2)


# ---------------------------------------------------------------------------
# Goblin Gang (Common, 3 elixir): 3 Goblins + 3 Spear Goblins
# ---------------------------------------------------------------------------

class GoblinGangAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("GoblinGang"), 3)

    def test_three_goblins_and_three_spear_goblins(self):
        rows = sorted(u.row for u in _bodies("GoblinGang"))
        self.assertEqual(rows, ["Goblin"] * 3 + ["SpearGoblin"] * 3)

    def test_goblin_stats(self):
        goblin = [u for u in _bodies("GoblinGang") if u.row == "Goblin"][0]
        self.assertEqual(goblin.hp.maximum, 202)
        self.assertEqual(goblin.damage, 125)
        self.assertEqual(goblin.config.hit_speed, 1100)
        self.assertEqual(goblin.config.range, 500)
        self.assertTrue(goblin.config.attacks_ground)
        self.assertFalse(goblin.config.attacks_air)

    def test_spear_goblin_stats(self):
        spear = [u for u in _bodies("GoblinGang") if u.row == "SpearGoblin"][0]
        self.assertEqual(spear.hp.maximum, 133)
        self.assertEqual(spear.config.range, 5000)
        self.assertTrue(spear.config.attacks_air and spear.config.attacks_ground)
        # The wiki page says 1.7 s; the current shipped SpearGoblin row says 1600 ms
        # (speargoblin.toml HitSpeed). The engine equals the shipped table.
        self.assertEqual(spear.config.hit_speed, 1600)

    def test_spear_goblin_damage_on_air(self):
        # Only the Spear Goblins reach an air dummy: 81 each (wiki spear_dmg_11).
        damage = set(_hit_damage("GoblinGang", dummy="LavaHound", distance=2500))
        self.assertEqual(damage, {81})


# ---------------------------------------------------------------------------
# Goblin Giant (Epic, 6 elixir)
# ---------------------------------------------------------------------------

class GoblinGiantAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("GoblinGiant"), 6)

    def test_giant_stats(self):
        giant = [u for u in _bodies("GoblinGiant") if u.row == "GoblinGiant"][0]
        self.assertEqual(giant.hp.maximum, 3110)  # wiki Cards table
        self.assertEqual(giant.damage, 176)
        self.assertEqual(giant.config.hit_speed, 1500)
        self.assertEqual(giant.config.range, 1200)
        self.assertTrue(giant.config.target_only_buildings)
        self.assertEqual(giant.speed_config.speed, 60)

    # Fixed 2026-12-01 (riders.py, attached riders): was a real-game mismatch.
    def test_two_spear_goblin_riders(self):
        riders = [u for u in _bodies("GoblinGiant") if u.row != "GoblinGiant"]
        self.assertEqual(len(riders), 2)

    # Fixed 2026-12-01 (riders.py, attached riders): was a real-game mismatch.
    def test_riders_hit_air(self):
        damage = _hit_damage("GoblinGiant", dummy="LavaHound", distance=3000, ms=5000)
        self.assertIn(81, damage)


# ---------------------------------------------------------------------------
# Goblin Hut (Rare building, 4 elixir; reworked 2025)
# ---------------------------------------------------------------------------

class GoblinHutAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("GoblinHut"), 4)

    def test_hut_stats(self):
        hut = _bodies("GoblinHut")[0]
        self.assertEqual(hut.hp.maximum, 1180)
        self.assertEqual(hut.life_time, 30000)

    def test_spawns_spear_goblins_when_an_enemy_is_near(self):
        battle = _battle("GoblinHut")
        _play(battle, "GoblinHut", 9000, 9000)
        _dummy(battle, "Golem", 9000, 13000)
        for _ in range(10000 // TICK_MS):
            battle.step()
        self.assertGreaterEqual(len(_troops(battle, 0, "SpearGoblin")), 3)


# ---------------------------------------------------------------------------
# Goblin Machine (Legendary, 5 elixir)
# ---------------------------------------------------------------------------

class GoblinMachineAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("GoblinMachine"), 5)

    def test_body_and_melee(self):
        machine = _bodies("GoblinMachine")[0]
        self.assertEqual(machine.hp.maximum, 2265)
        self.assertEqual(machine.config.hit_speed, 1200)
        self.assertEqual(machine.config.range, 1200)
        self.assertFalse(machine.config.attacks_air)
        self.assertEqual(set(_hit_damage("GoblinMachine")), {232})

    def test_melee_first_hit(self):
        self.assertEqual(_first_hit_after_deploy("GoblinMachine"), 500)

    @_mismatch("real-game mismatch: a rocket every 3.5 s at 2.5-5 tiles, 304 damage, "
               "r 1.5 (wiki vars; goblin_machine.toml 119 Common), real 304 vs engine no rocket")
    def test_rocket(self):
        damage = _hit_damage("GoblinMachine", distance=4000, ms=8000)
        self.assertIn(304, damage)


# ---------------------------------------------------------------------------
# Goblins (Common, 2 elixir)
# ---------------------------------------------------------------------------

class GoblinsAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("Goblins"), 2)

    def test_four_goblins(self):
        bodies = _bodies("Goblins")
        self.assertEqual([u.row for u in bodies], ["Goblin"] * 4)
        self.assertEqual({u.hp.maximum for u in bodies}, {202})
        self.assertEqual({u.speed_config.speed for u in bodies}, {120})

    def test_damage(self):
        self.assertEqual(set(_hit_damage("Goblins")), {125})


# ---------------------------------------------------------------------------
# Goblinstein (Champion, 5 elixir): the Doctor and the Monster
# ---------------------------------------------------------------------------

class GoblinsteinAudit(unittest.TestCase):

    def _parts(self):
        bodies = _bodies("Goblinstein")
        monster = [u for u in bodies if u.row == "Goblinstein"][0]
        doctor = [u for u in bodies if u.row == "goblinstein_doctor"][0]
        return monster, doctor

    def test_cost(self):
        self.assertEqual(_cost("Goblinstein"), 5)

    def test_monster_stats(self):
        monster, _ = self._parts()
        self.assertEqual(monster.hp.maximum, 2240)  # wiki Cards table
        self.assertEqual(monster.damage, 128)
        self.assertEqual(monster.config.hit_speed, 1500)
        self.assertEqual(monster.config.range, 1200)

    # Marker removed: generate_card_data TABLE_FLAG_ROWS carries the table's
    # TargetOnlyBuildings / IgnorePushback onto the goblinstein row.
    def test_monster_targets_buildings_only(self):
        monster, _ = self._parts()
        self.assertTrue(monster.config.target_only_buildings)

    def test_doctor_stats(self):
        _, doctor = self._parts()
        self.assertEqual(doctor.hp.maximum, 721)
        self.assertEqual(doctor.config.range, 5500)
        self.assertEqual(doctor.config.hit_speed, 1800)
        self.assertTrue(doctor.config.attacks_air and doctor.config.attacks_ground)

    def test_doctor_damage_and_stun(self):
        # The wiki page's level-11 variable says 92; the shipped prj_goblinstein_doctor
        # row says 53 Common (= 135 at level 11) and the engine equals the table.
        # Low confidence on the wiki number (its monster HP 2393 is also stale).
        damage = _hit_damage("Goblinstein", dummy="LavaHound", distance=2500)
        self.assertEqual(set(damage), {135})
        battle = _battle("Goblinstein")
        _play(battle, "Goblinstein", 9000, 11500)
        victim = _dummy(battle, "LavaHound", 9000, 14000)[0]
        damage, stun = _first_hit_stun(battle, victim, 4000)
        self.assertEqual((damage, stun), (135, 500))  # wiki Stun Duration 0.5 s


# ---------------------------------------------------------------------------
# Golden Knight (Champion, 4 elixir)
# ---------------------------------------------------------------------------

class GoldenKnightAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("GoldenKnight"), 4)

    def test_stats(self):
        knight = _bodies("GoldenKnight")[0]
        self.assertEqual(knight.hp.maximum, 1799)
        self.assertEqual(knight.config.hit_speed, 900)
        self.assertEqual(knight.config.range, 1200)
        self.assertEqual(set(_hit_damage("GoldenKnight")), {168})  # VH 2026-10-05

    def test_first_hit(self):
        self.assertEqual(_first_hit_after_deploy("GoldenKnight"), 200)

    def test_has_an_ability_charge(self):
        self.assertEqual(_bodies("GoldenKnight")[0].ability_charges, 1)


# ---------------------------------------------------------------------------
# Golem (Epic, 8 elixir)
# ---------------------------------------------------------------------------

class GolemAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("Golem"), 8)

    def test_stats(self):
        golem = _bodies("Golem")[0]
        self.assertEqual(golem.hp.maximum, 5120)
        self.assertEqual(golem.damage, 312)
        self.assertEqual(golem.config.hit_speed, 2500)
        self.assertEqual(golem.config.range, 750)
        self.assertTrue(golem.config.target_only_buildings)
        self.assertEqual(golem.config.sight_range, 7500)  # VH
        self.assertEqual(golem.speed_config.speed, 45)
        self.assertEqual(golem.deploy_countdown + TICK_MS, 3000)

    def test_damage_to_a_crown_tower(self):
        battle = _battle("Golem")
        tower = _tower(battle, 1, "left")
        _spawn(battle, 0, "Golem", 3500, 23000, deploy_ms=0)
        damage = [loss for _, _, loss in _losses(battle, [tower], 6000)]
        self.assertEqual(set(damage), {312})

    def test_two_golemites(self):
        battle, _, _, _ = _kill_and_measure("Golem")
        mites = _troops(battle, 0, "Golemite")
        self.assertEqual(len(mites), 2)
        self.assertEqual({u.hp.maximum for u in mites}, {1039})
        self.assertEqual({u.damage for u in mites}, {84})

    def test_death_damage(self):
        _, _, _, losses = _kill_and_measure("Golem")
        self.assertEqual(losses[0][2], 225)

    def test_golemite_death_damage(self):
        _, _, _, losses = _kill_and_measure("Golemite")
        self.assertEqual(losses[0][2], 99)


# ---------------------------------------------------------------------------
# Graveyard (Legendary spell, 5 elixir)
# ---------------------------------------------------------------------------

def _graveyard_spawn_times():
    battle = _battle("Graveyard")
    battle.sides[0].elixir = 100000
    t0 = battle.time_ms
    battle.play_card(0, "Graveyard", 9000, 20000)
    seen = {}
    bodies = []
    for _ in range(12000 // TICK_MS):
        battle.step()
        for u in battle.units:
            if u.side == 0 and u.kind not in ("king", "princess") and u.id not in seen:
                seen[u.id] = battle.time_ms - t0
                bodies.append(u)
    return bodies, sorted(seen.values())


class GraveyardAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("Graveyard"), 5)

    def test_first_skeleton_at_2_2_s(self):
        _, times = _graveyard_spawn_times()
        self.assertLessEqual(abs(times[0] - 2200), TICK_MS)

    def test_twelve_skeletons(self):
        _, times = _graveyard_spawn_times()
        self.assertEqual(len(times), 12)

    def test_skeleton_stats(self):
        bodies, _ = _graveyard_spawn_times()
        self.assertEqual({u.row for u in bodies}, {"Skeleton"})
        self.assertEqual({u.hp.maximum for u in bodies}, {81})
        self.assertEqual({u.damage for u in bodies}, {81})
        self.assertEqual({u.speed_config.speed for u in bodies}, {90})

    def test_skeleton_hit_speed(self):
        bodies, _ = _graveyard_spawn_times()
        self.assertEqual(bodies[0].config.hit_speed, 1100)


# ---------------------------------------------------------------------------
# Guards (Epic, 3 elixir)
# ---------------------------------------------------------------------------

class GuardsAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("SkeletonWarriors"), 3)

    def test_three_guards(self):
        bodies = _bodies("SkeletonWarriors")
        self.assertEqual([u.row for u in bodies], ["SkeletonWarrior"] * 3)
        guard = bodies[0]
        self.assertEqual(guard.hp.maximum, 81)
        self.assertEqual(guard.config.hit_speed, 1000)
        self.assertEqual(guard.config.range, 1600)
        self.assertEqual(guard.speed_config.speed, 90)

    def test_damage(self):
        self.assertEqual(set(_hit_damage("SkeletonWarriors")), {117})

    def test_shield(self):
        guard = _bodies("SkeletonWarriors")[0]
        self.assertEqual(guard.hp.shield_maximum, 256)


# ---------------------------------------------------------------------------
# Heal (the retired 2016-2020 spell) and Heal Spirit (Rare, 1 elixir)
# ---------------------------------------------------------------------------

class HealAudit(unittest.TestCase):
    """The snapshot lists "Heal", the retired spell (wiki page: 2 s, radius 4). It is
    not in the live card pool; its client card key now plays the Heal Spirit (the
    Heal spell row has spell_as_deploy and summon_character HealSpirit).
    Fixed 2026-12-01 (heal-spirit): "Heal" is no longer in SPELL_CARDS."""

    def test_heal_card_summons_a_heal_spirit(self):
        rows = [u.row for u in _bodies("Heal")]
        self.assertEqual(rows, ["HealSpirit"])


class HealSpiritAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("HealSpirit"), 1)

    def test_stats(self):
        spirit = _bodies("HealSpirit")[0]
        self.assertEqual(spirit.hp.maximum, 215)
        self.assertEqual(spirit.config.range, 2500)
        self.assertEqual(spirit.speed_config.speed, 120)
        self.assertTrue(spirit.kamikaze)
        self.assertEqual(_hit_damage("HealSpirit"), [110])

    def test_heals_friendly_troops(self):
        # The jump heals friendly troops within 2.5 tiles for 400 over 1 s (wiki;
        # healspirit.toml HealPerSecond 157). Fixed 2026-12-01 (heal-spirit):
        # Battle._impact_area_effect makes the HealSpirit area on impact.
        battle = _battle("HealSpirit")
        _dummy(battle, "Golem", 9000, 14000)
        friend = _spawn(battle, 0, "Golem", 9000, 13800, deploy_ms=DUMMY_DEPLOY_MS)[0]
        friend.hp.hit_points = 500
        _play(battle, "HealSpirit", 9000, 12000)
        for _ in range(3000 // TICK_MS):
            battle.step()
        self.assertGreaterEqual(friend.hp.hit_points, 880)


# ---------------------------------------------------------------------------
# Hog Rider (Rare, 4 elixir)
# ---------------------------------------------------------------------------

class HogRiderAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("HogRider"), 4)

    def test_stats(self):
        hog = _bodies("HogRider")[0]
        # Real 1697 HP / 317 damage; the curated 2023 Rare row lands within one
        # point (1696 / 318) at level 11 (REAL_GAME_STATS "table sweep").
        self.assertAlmostEqual(hog.hp.maximum, 1697, delta=1)
        self.assertAlmostEqual(hog.damage, 317, delta=1)
        self.assertEqual(hog.config.hit_speed, 1600)
        self.assertEqual(hog.config.range, 800)
        self.assertTrue(hog.config.target_only_buildings)
        self.assertEqual(hog.speed_config.speed, 120)

    def test_jumps_the_river(self):
        battle = _battle("HogRider")
        hog = _play(battle, "HogRider", 9000, 13000)[0]
        states = set()
        for _ in range(100):
            battle.step()
            if 15000 < hog.entity.y < 17000:
                states.add(hog.entity.state)
        self.assertIn(S.JUMPING, states)


# ---------------------------------------------------------------------------
# Hunter (Epic, 4 elixir)
# ---------------------------------------------------------------------------

class HunterAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("Hunter"), 4)

    def test_stats(self):
        hunter = _bodies("Hunter")[0]
        self.assertEqual(hunter.hp.maximum, 885)
        self.assertEqual(hunter.config.hit_speed, 2200)
        self.assertEqual(hunter.config.range, 4000)
        self.assertTrue(hunter.config.attacks_air)

    def test_bullet_damage(self):
        # Was {84} while the engine fired one bullet. With the volley
        # (special_attacks.py) all ten 84-damage bullets land on the dummy 1.5 tiles
        # away in the same tick, so each per-tick loss is 10 x 84.
        self.assertEqual(set(_hit_damage("Hunter")), {840})

    def test_ten_bullet_volley(self):
        battle = _battle("Hunter")
        _play(battle, "Hunter", 9000, 12500)
        victim = _dummy(battle, "Golem", 9000, 14000)
        hits = _losses(battle, victim, 2500)
        self.assertGreaterEqual(sum(loss for _, _, loss in hits), 672)  # >= 8 bullets


# ---------------------------------------------------------------------------
# Ice Golem (Rare, 2 elixir)
# ---------------------------------------------------------------------------

class IceGolemAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("IceGolemite"), 2)

    def test_stats(self):
        golem = _bodies("IceGolemite")[0]
        self.assertEqual(golem.hp.maximum, 1228)  # wiki Cards table
        self.assertEqual(golem.damage, 84)
        self.assertEqual(golem.config.hit_speed, 2500)
        self.assertTrue(golem.config.target_only_buildings)
        self.assertEqual(golem.speed_config.speed, 45)

    def test_death_damage(self):
        _, _, _, losses = _kill_and_measure("IceGolemite")
        self.assertEqual(losses[0][2], 84)

    # Fixed (physics-fix): FreezeIceGolemite is now the Ice Golem's death area
    # effect, so the nova slows (percent/time are the shipped data's).
    def test_death_slow(self):
        # The Musketeer kills the Ice Golem at about 0.9 s; the slow would last to ~3.4 s.
        _, body, dummy, _ = _kill_and_measure("IceGolemite", ms=1500)
        self.assertTrue(body.dead)
        self.assertLess(dummy.slow_multiplier, 1.0)


# ---------------------------------------------------------------------------
# Ice Spirit (Common, 1 elixir)
# ---------------------------------------------------------------------------

class IceSpiritAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("IceSpirits"), 1)

    def test_hit_points(self):
        self.assertEqual(_bodies("IceSpirits")[0].hp.maximum, 215)

    def test_damage_and_freeze(self):
        battle = _battle("IceSpirits")
        _play(battle, "IceSpirits", 9000, 12500)
        victim = _dummy(battle, "Golem", 9000, 14000)[0]
        # wiki: 110 damage, Freeze Duration 1.1 s (icespirits.toml BuffTime 1100).
        self.assertEqual(_first_hit_stun(battle, victim, 3000), (110, 1100))
        self.assertEqual(_losses(battle, [victim], 2000), [])  # kamikaze: one hit


# ---------------------------------------------------------------------------
# Ice Wizard (Legendary, 3 elixir)
# ---------------------------------------------------------------------------

class IceWizardAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("IceWizard"), 3)

    def test_stats(self):
        wizard = _bodies("IceWizard")[0]
        self.assertEqual(wizard.hp.maximum, 688)
        self.assertEqual(wizard.config.hit_speed, 1700)
        self.assertEqual(wizard.config.range, 5500)
        # 4.5 tiles: outside the 3-tile spawn damage (IceWizardCold), inside the range.
        self.assertEqual(set(_hit_damage("IceWizard", distance=4500)), {89})

    # Was a MISMATCH (2.45 s stun); fixed on main by cc1c6bc (projectile slow
    # TargetBuffs become slows, only freezes stay stuns).
    def test_hit_slows_and_does_not_stun(self):
        battle = _battle("IceWizard")
        _play(battle, "IceWizard", 9000, 12000)
        victim = _dummy(battle, "Golem", 9000, 14000)[0]
        _losses(battle, [victim], 2500)
        self.assertLessEqual(victim.stun_until_ms, battle.time_ms)
        self.assertLess(victim.slow_multiplier, 1.0)

    # Fixed 2026-12-02 (data-shipped): deploying deals 84 in 3 tiles (wiki Special
    # Damage 84 (Spawn)): the shipped AEO.IceWizardCold 33 at the body's level 11.
    def test_spawn_damage(self):
        battle = _battle("IceWizard")
        victim = _dummy(battle, "Golem", 9000, 14000)
        _play(battle, "IceWizard", 9000, 12000)
        hits = _losses(battle, victim, 1500)
        self.assertEqual(hits[0][2] if hits else 0, 84)


# ---------------------------------------------------------------------------
# Inferno Dragon (Legendary, 4 elixir) and Inferno Tower (Rare building, 5 elixir)
# ---------------------------------------------------------------------------

def _ramp(card, distance):
    damage = _hit_damage(card, distance=distance, ms=6000)
    stages = []
    for d in damage:
        if d not in stages:
            stages.append(d)
    return stages


class InfernoDragonAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("InfernoDragon"), 4)

    def test_stats(self):
        dragon = _bodies("InfernoDragon")[0]
        self.assertEqual(dragon.hp.maximum, 1295)
        self.assertTrue(dragon.entity.air)
        self.assertEqual(dragon.config.hit_speed, 400)
        self.assertEqual(dragon.config.range, 3500)

    def test_stage_one(self):
        self.assertEqual(_ramp("InfernoDragon", 2000)[0], 35)

    def test_ramp(self):
        self.assertEqual(_ramp("InfernoDragon", 2000)[:3], [35, 120, 422])


class InfernoTowerAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("InfernoTower"), 5)

    def test_stats(self):
        tower = _bodies("InfernoTower")[0]
        self.assertEqual(tower.hp.maximum, 1748)
        self.assertEqual(tower.life_time, 30000)
        self.assertEqual(tower.config.range, 6000)
        self.assertEqual(tower.config.hit_speed, 400)

    def test_stage_one(self):
        self.assertEqual(_ramp("InfernoTower", 3000)[0], 43)

    def test_ramp(self):
        self.assertEqual(_ramp("InfernoTower", 3000)[:3], [43, 158, 847])


# ---------------------------------------------------------------------------
# Knight (Common, 3 elixir)
# ---------------------------------------------------------------------------

class KnightAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("Knight"), 3)

    def test_stats(self):
        knight = _bodies("Knight")[0]
        self.assertEqual(knight.hp.maximum, 1766)
        self.assertEqual(knight.config.hit_speed, 1200)
        self.assertEqual(knight.config.range, 1200)
        self.assertFalse(knight.config.attacks_air)
        self.assertEqual(knight.deploy_countdown + TICK_MS, 1000)
        self.assertEqual(set(_hit_damage("Knight")), {202})

    def test_first_hit(self):
        self.assertEqual(_first_hit_after_deploy("Knight"), 500)

    def test_does_not_hit_air(self):
        self.assertEqual(_hit_damage("Knight", dummy="LavaHound", distance=1500), [])


# ---------------------------------------------------------------------------
# Lava Hound (Legendary, 7 elixir)
# ---------------------------------------------------------------------------

class LavaHoundAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("LavaHound"), 7)

    def test_stats(self):
        hound = _bodies("LavaHound")[0]
        self.assertEqual(hound.hp.maximum, 3581)
        self.assertTrue(hound.entity.air)
        self.assertTrue(hound.config.target_only_buildings)
        self.assertEqual(hound.config.range, 3500)
        self.assertEqual(hound.speed_config.speed, 45)

    def test_tower_damage_and_hit_speed(self):
        # VH 2026-10-05: 71 damage every 1.5 s.
        battle = _battle("LavaHound")
        tower = _tower(battle, 1, "left")
        _spawn(battle, 0, "LavaHound", 3500, 21000, deploy_ms=0)
        hits = _losses(battle, [tower], 8000)
        self.assertEqual({loss for _, _, loss in hits}, {71})
        self.assertEqual(set(_attack_intervals(hits)), {1500})

    def test_six_lava_pups(self):
        battle = _battle("LavaHound")
        hound = _spawn(battle, 0, "LavaHound", 9000, 12000, deploy_ms=0)[0]
        battle.step()
        before = _ids(battle)
        hound.hp.hit_points = 0
        battle.on_death(hound)
        battle.step()
        battle.step()
        pups = [u for u in battle.units if u.id not in before]
        self.assertEqual([u.row for u in pups], ["LavaPups"] * 6)
        pup = pups[0]
        self.assertEqual(pup.hp.maximum, 215)
        self.assertTrue(pup.entity.air)
        self.assertEqual(pup.config.hit_speed, 1700)
        self.assertEqual(pup.config.range, 1600)
        self.assertTrue(pup.config.attacks_air and pup.config.attacks_ground)

    def test_pup_damage(self):
        damage = _hit_damage("LavaHound", distance=1500)
        self.assertEqual(damage, [])  # the hound itself ignores troops
        battle = _battle("LavaHound")
        _spawn(battle, 0, "LavaPups", 9000, 12500, deploy_ms=0)
        victim = _dummy(battle, "Golem", 9000, 14000)
        self.assertEqual({loss for _, _, loss in _losses(battle, victim, 4000)}, {81})


# ---------------------------------------------------------------------------
# Lightning (Epic spell, 6 elixir)
# ---------------------------------------------------------------------------

def _lightning(targets):
    battle = _battle("Lightning")
    victims = []
    for card, x, y in targets:
        victims += _dummy(battle, card, x, y)
    battle.sides[0].elixir = 100000
    battle.play_card(0, "Lightning", 9000, 20000)
    return battle, victims, _losses(battle, victims, 3000)


class LightningAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("Lightning"), 6)

    def test_strike_damage(self):
        _, _, hits = _lightning([("Golem", 9000, 20000)])
        self.assertEqual(hits[0][2], 1057)

    def test_crown_tower_damage(self):
        battle = _battle("Lightning")
        tower = _tower(battle, 1, "left")
        battle.sides[0].elixir = 100000
        battle.play_card(0, "Lightning", 3500, 25500)
        hits = _losses(battle, [tower], 3000)
        self.assertEqual(hits[0][2], 265)

    def test_strikes_at_most_three_targets(self):
        _, victims, hits = _lightning([("Golem", 9000, 20000), ("Knight", 10000, 21000),
                                       ("Knight", 8000, 21000), ("Knight", 9000, 18500)])
        self.assertEqual(len({vid for _, vid, _ in hits}), 3)


# ---------------------------------------------------------------------------
# Little Prince (Champion, 3 elixir)
# ---------------------------------------------------------------------------

class LittlePrinceAudit(unittest.TestCase):

    def test_cost(self):
        self.assertEqual(_cost("LittlePrince"), 3)

    def test_stats(self):
        prince = _bodies("LittlePrince")[0]
        self.assertEqual(prince.hp.maximum, 698)
        self.assertEqual(prince.config.range, 5500)
        self.assertEqual(prince.config.hit_speed, 1200)
        self.assertTrue(prince.config.attacks_air)
        self.assertEqual(set(_hit_damage("LittlePrince", distance=3000)), {104})

    def test_attack_speed_ramp(self):
        battle = _battle("LittlePrince")
        _play(battle, "LittlePrince", 9000, 11000)
        victim = _dummy(battle, "Golem", 9000, 14000)
        intervals = _attack_intervals(_losses(battle, victim, 12000))
        self.assertLessEqual(min(intervals), 450)

    def test_has_an_ability_charge(self):
        self.assertEqual(_bodies("LittlePrince")[0].ability_charges, 1)


# ---------------------------------------------------------------------------
# Movement speed tiers (every troop of the slice)
# ---------------------------------------------------------------------------

# Real tier per body (wiki card pages; game units per 50 ms tick, docs/SPEED_UNIT.md).
SPEED_TIERS = {
    "Goblin": 120, "SpearGoblin": 120, "GoblinGiant": 60, "GoblinMachine": 60,
    "Goblinstein": 60, "goblinstein_doctor": 60, "GoldenKnight": 60, "Golem": 45,
    "SkeletonWarrior": 90, "HealSpirit": 120, "HogRider": 120, "Hunter": 60,
    "IceGolemite": 45, "IceSpirits": 120, "IceWizard": 60, "InfernoDragon": 60,
    "Knight": 60, "LavaHound": 45, "LittlePrince": 60,
}
SPEED_CARDS = ("GoblinGang", "GoblinGiant", "GoblinMachine", "Goblinstein", "GoldenKnight",
               "Golem", "SkeletonWarriors", "HealSpirit", "HogRider", "Hunter", "IceGolemite",
               "IceSpirits", "IceWizard", "InfernoDragon", "Knight", "LavaHound", "LittlePrince")


def _walk_tiles_per_second(card):
    battle = _battle(card)
    body = _play(battle, card, 3500, 9000)[0]
    for _ in range(80):
        battle.step()
    x0, y0 = body.entity.x, body.entity.y
    for _ in range(20):
        battle.step()
    return math.hypot(body.entity.x - x0, body.entity.y - y0) / 1000.0


class SpeedAudit(unittest.TestCase):

    def test_tiers(self):
        for card in SPEED_CARDS:
            for body in _bodies(card):
                if body.entity.attached:
                    # An attached rider (riders.py) is placed on its parent and
                    # never walks; its speed column is not a walking tier.
                    continue
                with self.subTest(card=card, row=body.row):
                    self.assertEqual(body.speed_config.speed, SPEED_TIERS[body.row])

    def test_walking_ratios_follow_the_tiers(self):
        # The real tiers are proportional (wiki speed tiers) and the absolute
        # conversion is tier / 50 tiles/s (Knight 1.2), as the game's recorded
        # traces show (docs/SPEED_UNIT.md; the "tiles per minute" reading,
        # Knight 1.0, is refuted).
        knight = _walk_tiles_per_second("Knight")
        self.assertAlmostEqual(knight, 1.2, places=3)
        for card, tier in (("HogRider", 120), ("SkeletonWarriors", 90), ("IceGolemite", 45)):
            with self.subTest(card=card):
                self.assertAlmostEqual(_walk_tiles_per_second(card) / knight, tier / 60.0,
                                       places=2)


if __name__ == "__main__":
    unittest.main()
