"""Building and spawner mechanics measured against the REAL game.

Each class pins one real-game rule (level 11, the October 2026 balance unless a
test says otherwise):

- Elixir Collector: +1 elixir every 15 s for its 110 s life (Supercell October 2026
  balance notes via AccountShark; docs/REAL_GAME_MECHANICS.md B1), and 1 more
  elixir to its owner when it is destroyed or expires (the row's ManaOnDeath 1).
- Elixir Golem: its opponent gains 1 elixir when the Golem dies, 0.5 for each
  Golemite and 0.5 for each Elixir Blob, 4 in all (the rows'
  ManaOnDeathForOpponent 1000 / 500 / 500 thousandths).
- Tesla: hides underground while it has nothing to shoot (0.8 s down, the row's
  HidesWhenNotAttacking / HideTimeMs 800 / UpTimeMs 800); hidden, no troop can
  target it and only an area that reaches hidden units (Earthquake's
  AffectsHidden) damages it; it pops up when an enemy comes into its range.
- Goblin Hut (2025 rework, row GoblinHut_Rework): sleeps until an enemy is within
  6 tiles (Range 6000 plus its 1000 collision radius, to the enemy's edge), then
  releases a Spear Goblin at once and one every 2.2 s while the enemy stays.
- Goblin Drill: placeable on the enemy side; tunnels from the King Tower, surfaces
  with an area hit and knock-back, and becomes a 10 s building (1313 HP at level 11)
  releasing a Goblin every 3 s (the first 1 s after its 1 s deploy) and 2 Goblins
  when destroyed.
- Barbarian Barrel: a Barbarian pops out where the 4.5-tile roll ends
  (BarbLogProjectileRolling SpawnCharacter Barbarian, deploy 1000 ms); The Log
  releases nothing. Barbarian Launcher: each shot lands a Barbarian where it hits.
- Suspicious Bush: when it breaks, two Bush Goblins pop out beside it (the dummy
  death area effect's spawn group: 625 / 675 ms, half a tile either side).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, TICK_MS

SCALE = 10000


def _battle(cards0, cards1=None):
    cards1 = cards1 or cards0
    deck0 = tuple(cards0) + ("Knight",) * (8 - len(cards0))
    deck1 = tuple(cards1) + ("Knight",) * (8 - len(cards1))
    return Battle(decks=(deck0, deck1))


def _play(battle, side, card, x, y):
    battle.sides[side].elixir = 10 * SCALE
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
    return battle.play_card(side, card, x, y)


def _units(battle, side=None, row=None):
    return [u for u in battle.units
            if (side is None or u.side == side)
            and (row is None or u.card == row or u.row == row)
            and not u.dead and u.kind not in ("king", "princess")]


def _first(battle, side, row, limit=80):
    for _ in range(limit):
        found = _units(battle, side, row)
        if found:
            return found[0]
        battle.step()
    raise AssertionError("no %s for side %d" % (row, side))


def _bonus_ticks(battle, ticks):
    """Steps with both bars emptied each tick; returns {tick: side-0 extra gain}.

    Both sides regenerate alike, so side 0's gain less side 1's is what a side-0
    building or death adds on that tick.
    """
    out = {}
    for _ in range(ticks):
        battle.sides[0].elixir = 0
        battle.sides[1].elixir = 0
        battle.step()
        extra = battle.sides[0].elixir - battle.sides[1].elixir
        if extra:
            out[battle.tick - 1] = extra
    return out


class ElixirCollectorTest(unittest.TestCase):

    def _collector(self):
        battle = _battle(["ElixirCollector"])
        self.assertTrue(_play(battle, 0, "ElixirCollector", 9000, 5000))
        collector = _first(battle, 0, "ElixirCollector")
        return battle, collector

    def test_pumps_one_elixir_every_15_seconds(self):
        battle, _ = self._collector()
        bonus = _bonus_ticks(battle, 1300)  # 65 s
        self.assertTrue(bonus)
        self.assertEqual(set(bonus.values()), {SCALE})
        ticks = sorted(bonus)
        gaps = [b - a for a, b in zip(ticks, ticks[1:])]
        self.assertEqual(gaps, [15000 // TICK_MS] * (len(ticks) - 1))
        # The first pump is 15 s after the 1 s deploy ends.
        self.assertAlmostEqual(ticks[0] * TICK_MS, 16000, delta=100)
        self.assertEqual(len(ticks), 4)

    def test_destroyed_collector_gives_one_elixir(self):
        battle, collector = self._collector()
        _bonus_ticks(battle, 40)
        collector.hp.hit_points = 0
        bonus = _bonus_ticks(battle, 2)
        self.assertEqual(sum(bonus.values()), SCALE)

    def test_expiry_pays_the_death_elixir_too(self):
        # 110 s life: 7 pumps (at 16, 31, ..., 106 s) and the death payout on expiry.
        battle, collector = self._collector()
        bonus = _bonus_ticks(battle, 2300)
        self.assertTrue(collector.dead)
        self.assertEqual(sum(bonus.values()), 8 * SCALE)
        # Deploy 1 s + life 110 s; the engine's integer lifetime decay (crforge
        # HitPoints.decayStepOf) runs ~1.5 s over the nominal life.
        self.assertAlmostEqual(max(bonus) * TICK_MS, 111000, delta=1500)


class ElixirGolemDeathElixirTest(unittest.TestCase):

    def _kill_all(self, battle, row):
        for unit in _units(battle, 0, row):
            unit.hp.hit_points = 0

    def test_opponent_gains_4_elixir_over_the_three_stages(self):
        battle = _battle(["ElixirGolem"])
        self.assertTrue(_play(battle, 0, "ElixirGolem", 9000, 5000))
        _first(battle, 0, "ElixirGolem1")
        for _ in range(25):  # past the 1 s deploy: a deploying body does not die
            battle.step()
        gains = []
        for row, children, count in (("ElixirGolem1", "ElixirGolem2", 2),
                                     ("ElixirGolem2", "ElixirGolem4", 4),
                                     ("ElixirGolem4", None, 0)):
            self._kill_all(battle, row)
            battle.sides[0].elixir = 0
            battle.sides[1].elixir = 0
            battle.step()
            gains.append(battle.sides[1].elixir - battle.sides[0].elixir)
            if children:
                _first(battle, 0, children)
                self.assertEqual(len(_units(battle, 0, children)), count)
                for _ in range(3):
                    battle.step()
        # Golem 1, two Golemites 0.5 each, four Blobs 0.5 each.
        self.assertEqual(gains, [SCALE, SCALE, 2 * SCALE])

    def test_owner_gains_nothing(self):
        battle = _battle(["ElixirGolem"])
        self.assertTrue(_play(battle, 0, "ElixirGolem", 9000, 5000))
        golem = _first(battle, 0, "ElixirGolem1")
        for _ in range(25):
            battle.step()
        golem.hp.hit_points = 0
        battle.sides[0].elixir = 0
        battle.sides[1].elixir = 0
        battle.step()
        self.assertLessEqual(battle.sides[0].elixir, battle.sides[1].elixir)


class TeslaHidesTest(unittest.TestCase):
    TESLA = (9000, 12000)

    def _hidden_tesla(self, deck1=("Musketeer", "Fireball", "Earthquake")):
        battle = _battle(["Tesla"], list(deck1))
        battle._spawn(0, "Tesla", *self.TESLA)
        tesla = _units(battle, 0, "Tesla")[0]
        for _ in range(60):  # 1 s deploy, then 0.8 s going down
            battle.step()
        return battle, tesla

    def test_hides_0_8_seconds_after_deploying_with_no_target(self):
        battle = _battle(["Tesla"])
        battle._spawn(0, "Tesla", *self.TESLA)
        tesla = _units(battle, 0, "Tesla")[0]
        seen = []
        for _ in range(60):
            battle.step()
            seen.append(tesla.hidden)
        first = seen.index(True)
        # Deploy 1000 ms, then the counter climbs 50 a tick to 800.
        self.assertAlmostEqual(first * TICK_MS, 1800, delta=100)
        self.assertTrue(all(seen[first:]))
        self.assertEqual(tesla.view.hidden_countdown_ms, 1)

    def _ticks_to_hide(self, speed=None):
        battle = _battle(["Tesla"])
        battle._spawn(0, "Tesla", *self.TESLA)
        tesla = _units(battle, 0, "Tesla")[0]
        if speed is not None:
            tesla.apply_status("SpeedBuff", 10 ** 9, speed, speed)
        for tick in range(1, 80):
            battle.step()
            if tesla.hidden:
                return tick - 1000 // TICK_MS
        raise AssertionError("the Tesla never hid")

    def test_going_down_runs_at_the_speed_buffs_pace(self):
        # Rage (speed 135%, the Rage buff row) makes a building go about its
        # timers faster, a slow (Ice Wizard's 65%) slower; the hide counter steps
        # by 50 scaled the same way (crforge CharacterEntity.hideVisit:
        # getBuffs().speed(TICK_MS)): 800 ms down is 16 steps of 50, 12 of 67
        # under Rage, 25 of 32 under the slow (the first step lands on the tick
        # the deploy ends, so each count reads one less after it).
        base = self._ticks_to_hide()
        self.assertEqual(base, 16 - 1)
        self.assertEqual(self._ticks_to_hide(1.35), base - 4)
        self.assertEqual(self._ticks_to_hide(0.65), base + 9)

    def test_hidden_tesla_is_not_targeted_by_a_troop_that_outranges_it(self):
        # A Musketeer reaches 7000 centre to centre, the Tesla 6500: at 6800 only
        # the Musketeer could shoot, and a hidden Tesla is not a candidate.
        battle, tesla = self._hidden_tesla()
        battle._spawn(1, "Musketeer", self.TESLA[0], self.TESLA[1] + 6800, deploy_ms=0)
        musketeer = battle.units[-1]
        musketeer.speed_config.speed = 0
        hp = tesla.hp.hit_points
        for _ in range(80):
            battle.step()
            reference = musketeer.target.reference
            self.assertFalse(reference is not None and reference.entity is tesla.entity)
        self.assertTrue(tesla.hidden)
        # Only its lifetime decay took hit points.
        self.assertGreater(tesla.hp.hit_points, hp - 200)

    def test_pops_up_and_shoots_an_enemy_in_range(self):
        battle, tesla = self._hidden_tesla()
        self.assertTrue(tesla.hidden)
        battle._spawn(1, "Knight", self.TESLA[0], self.TESLA[1] + 4000, deploy_ms=0)
        knight = battle.units[-1]
        knight.speed_config.speed = 0
        full = knight.hp.hit_points
        battle.step()
        self.assertFalse(tesla.hidden)
        for _ in range(40):
            battle.step()
        self.assertLess(knight.hp.hit_points, full)
        self.assertFalse(tesla.hidden)

    def _spell_damage(self, spell):
        """What the spell took off a hidden Tesla over 3 s, the decay excluded."""
        lost = []
        for cast in (False, True):
            battle, tesla = self._hidden_tesla(deck1=(spell,))
            before = tesla.hp.hit_points
            if cast:
                self.assertTrue(_play(battle, 1, spell, *self.TESLA))
            for _ in range(60):
                battle.step()
            lost.append(before - tesla.hp.hit_points)
        return lost[1] - lost[0], tesla

    def test_fireball_passes_a_hidden_tesla(self):
        # Fireball's area has no AffectsHidden.
        lost, tesla = self._spell_damage("Fireball")
        self.assertTrue(tesla.hidden)
        self.assertEqual(lost, 0)

    def test_earthquake_reaches_a_hidden_tesla(self):
        # Supercell, Season 9 balance changes (3 Mar 2020): "When Tesla is
        # underground, Earthquake will now damage it."
        lost, tesla = self._spell_damage("Earthquake")
        self.assertGreater(lost, 300)

    def test_poison_passes_a_hidden_tesla(self):
        # Supercell, June 2026 balance changes: the Tesla is "untouchable by
        # spells while underground" - Earthquake and Freeze (AffectsHidden) are
        # the stated exceptions, Poison is not one.
        lost, tesla = self._spell_damage("Poison")
        self.assertTrue(tesla.hidden)
        self.assertEqual(lost, 0)

    def test_freeze_reaches_a_hidden_tesla(self):
        # Season 9 notes: "Freeze already affects an underground Tesla".
        battle, tesla = self._hidden_tesla(deck1=("Freeze",))
        self.assertTrue(_play(battle, 1, "Freeze", *self.TESLA))
        for _ in range(10):
            battle.step()
        self.assertGreater(tesla.stun_until_ms, battle.time_ms)


class GoblinHutTest(unittest.TestCase):
    HUT = (9000, 10000)

    def _run(self, enemy_dy, ticks=300):
        battle = _battle(["GoblinHut"])
        battle._spawn(0, "GoblinHut", *self.HUT)
        for _ in range(100):
            battle.step()
        self.assertEqual(_units(battle, 0, "SpearGoblin"), [])
        battle._spawn(1, "Golem", self.HUT[0], self.HUT[1] + enemy_dy, deploy_ms=0)
        golem = battle.units[-1]
        golem.speed_config.speed = 0
        born = {}
        for _ in range(ticks):
            battle.step()
            for unit in _units(battle, 0, "SpearGoblin"):
                born.setdefault(unit.id, battle.tick)
        return sorted(born.values())

    def test_releases_a_spear_goblin_every_2_2_seconds_with_an_enemy_near(self):
        born = self._run(6500)
        self.assertGreaterEqual(len(born), 6)
        self.assertLessEqual(born[0] - 100, 2)
        gaps = {b - a for a, b in zip(born, born[1:])}
        self.assertEqual(gaps, {2200 // TICK_MS})

    def test_sleeps_with_no_enemy_within_6_tiles(self):
        # Golem radius 750: reach is 1000 + 6000 + 750 = 7750 centre to centre.
        self.assertEqual(self._run(8000), [])

    def test_uses_the_reworked_row(self):
        battle = _battle(["GoblinHut"])
        battle._spawn(0, "GoblinHut", *self.HUT)
        self.assertEqual(battle.units[-1].row, "GoblinHut_Rework")


class GoblinDrillTest(unittest.TestCase):

    def _play(self, x, y, victim=None):
        battle = _battle(["GoblinDrill"])
        knight = None
        if victim is not None:
            battle._spawn(1, "Knight", victim[0], victim[1], deploy_ms=0)
            knight = battle.units[-1]
            knight.speed_config.speed = 0
        self.assertTrue(_play(battle, 0, "GoblinDrill", x, y))
        return battle, knight

    def _surface(self, battle, limit=200):
        for _ in range(limit):
            battle.step()
            drills = _units(battle, 0, "GoblinDrill")
            drills = [u for u in drills if u.row == "GoblinDrill"]
            if drills:
                return drills[0]
        raise AssertionError("the Goblin Drill never surfaced")

    def test_tunnels_from_the_king_and_surfaces_as_a_building_on_the_enemy_side(self):
        battle, _ = self._play(9000, 20000)
        dig = _first(battle, 0, "GoblinDrillDig")
        self.assertEqual(dig.kind, "troop")
        self.assertEqual(dig.entity.state, S.SPAWN_PATHFIND)
        played = battle.tick
        drill = self._surface(battle)
        # 17 tiles underground at SpawnPathfindSpeed 300: well over a second.
        self.assertGreater((battle.tick - played) * TICK_MS, 2000)
        self.assertEqual(drill.kind, "building")
        self.assertGreater(drill.entity.y, 16000)
        self.assertEqual(drill.hp.maximum, 1313)
        self.assertEqual(drill.life_time, 10000)
        self.assertTrue(dig.dead)

    def test_surfacing_hits_and_pushes_a_nearby_troop(self):
        battle, knight = self._play(9000, 7000, victim=(9000, 8000))
        before = (knight.hp.hit_points, knight.entity.y)
        self._surface(battle)
        battle.step()
        self.assertLess(knight.hp.hit_points, before[0])
        self.assertNotEqual(knight.entity.y, before[1])

    def test_releases_a_goblin_every_3_seconds(self):
        battle, _ = self._play(9000, 8000)
        self._surface(battle)
        surfaced = battle.tick
        born = {}
        for _ in range(240):
            battle.step()
            for unit in _units(battle, 0, "Goblin"):
                born.setdefault(unit.id, battle.tick)
        ticks = sorted(born.values())
        # Deploy 1 s, then SpawnStartTime 1 s, then SpawnPauseTime 3 s.
        self.assertAlmostEqual((ticks[0] - surfaced) * TICK_MS, 2000, delta=100)
        self.assertEqual([b - a for a, b in zip(ticks, ticks[1:3])], [60, 60])

    def test_first_goblin_comes_1_second_after_the_deploy_ends(self):
        # Supercell, October balance changes (24 Oct 2025): "First Goblin Spawn
        # Speed: 0.8s -> 1s". The card's stat sheet (elixirdeck.org, October
        # 2026) lists Deploy time 1 s and First spawn 1 s as separate stats: the
        # first spawn counts from the end of the deploy (SpawnStartTime 1000,
        # crforge UnitData: "counted from the end of its deploy"), so the first
        # Goblin is 2 s after the drill breaks the surface.
        battle, _ = self._play(9000, 8000)
        drill = self._surface(battle)
        deployed = None
        for _ in range(80):
            battle.step()
            if deployed is None and drill.entity.state != S.DEPLOYING:
                deployed = battle.tick
            if _units(battle, 0, "Goblin"):
                break
        self.assertIsNotNone(deployed)
        self.assertAlmostEqual((battle.tick - deployed) * TICK_MS, 1000, delta=TICK_MS)

    def test_a_drill_seen_on_its_tile_is_the_building(self):
        # The vision fold injects what the camera shows: a Goblin Drill on the
        # enemy side is the surfaced building, not a dig that walks off.
        from crsim import bridge as B
        b = B.Bridge()
        b.inject(1, "Knight", 9000, 8000)
        knight = b.battle.units[-1]
        knight.speed_config.speed = 0
        hp = knight.hp.hit_points
        unit_id = b.inject(0, "GoblinDrill", 9000, 7000)
        drill = [u for u in b.battle.units if u.id == unit_id][0]
        self.assertEqual(drill.row, "GoblinDrill")
        self.assertEqual(drill.kind, "building")
        self.assertEqual(drill.hp.maximum, 1313)
        self.assertEqual(drill.entity.state, S.DEPLOYING)
        self.assertEqual(_units(b.battle, 0, "GoblinDrillDig"), [])
        # Seen at its first frame: the surfacing hit lands on the Knight.
        self.assertLess(knight.hp.hit_points, hp)
        # A re-sighting is the same building, not a second one.
        self.assertEqual(b.inject(0, "GoblinDrill", 9000, 7000, deploy_ticks=5), unit_id)
        b.step(80)
        self.assertEqual(len(_units(b.battle, 0, "GoblinDrill")), 1)
        self.assertGreaterEqual(len(_units(b.battle, 0, "Goblin")), 1)

    def test_a_drill_first_seen_late_does_not_hit_again(self):
        from crsim import bridge as B
        b = B.Bridge()
        b.inject(1, "Knight", 9000, 8000)
        knight = b.battle.units[-1]
        hp = knight.hp.hit_points
        b.inject(0, "GoblinDrill", 9000, 7000, deploy_ticks=10)
        self.assertEqual(knight.hp.hit_points, hp)

    def test_destroyed_drill_releases_two_goblins(self):
        battle, _ = self._play(9000, 8000)
        drill = self._surface(battle)
        for _ in range(25):
            battle.step()
        before = len(_units(battle, 0, "Goblin"))
        drill.hp.hit_points = 0
        battle.step()
        battle.step()
        self.assertEqual(len(_units(battle, 0, "Goblin")) - before, 2)


class BarbarianBarrelTest(unittest.TestCase):

    def _roll(self, card):
        battle = _battle([card])
        self.assertTrue(_play(battle, 0, card, 9000, 8000))
        for _ in range(60):
            battle.step()
            found = _units(battle, 0, "Barbarian")
            if found:
                return battle, found
        return battle, []

    def test_a_barbarian_pops_out_at_the_end_of_the_roll(self):
        battle, found = self._roll("BarbLog")
        self.assertEqual(len(found), 1)
        barbarian = found[0]
        # Rolled ProjectileRange 4500 up its lane from the cast point.
        # The cast lands on its tile centre (within 500 of the point).
        self.assertLessEqual(abs(barbarian.entity.x - 9000), 500)
        self.assertAlmostEqual(barbarian.entity.y, 8000 + 4500, delta=600)
        self.assertEqual(barbarian.entity.state, S.DEPLOYING)
        self.assertAlmostEqual(battle.tick * TICK_MS, 4500 * TICK_MS // 200, delta=150)

    def test_the_log_releases_nothing(self):
        _, found = self._roll("Log")
        self.assertEqual(found, [])


class BarbarianLauncherTest(unittest.TestCase):

    def test_each_shot_lands_a_barbarian_on_its_target(self):
        battle = _battle(["BarbarianLauncher"])
        battle._spawn(0, "BarbarianLauncher", 9000, 8000)
        # On land (was (9000, 16000), a river cell: an impact's ground child is now
        # relocated off water, CharacterSpawns.impactSpawn :505-522, docs/FUZZ.md F5).
        battle._spawn(1, "Golem", 9000, 14500, deploy_ms=0)
        golem = battle.units[-1]
        golem.speed_config.speed = 0
        # NO_MOVE as well: each Barbarian lands on the Golem and the push pass
        # (it runs for an attacking unit too, as crforge) would otherwise shove
        # the Golem, so the flights and the arrival ticks would drift by a
        # tick. NO_MOVE keeps it out of the push (RouteFollower.follow).
        from crsim.movement import set_flag_now
        set_flag_now(golem.entity, "NO_MOVE", True)
        born = {}
        queued = []
        for _ in range(300):
            before = len(battle.pending_spawns)
            battle.step()
            queued += battle.pending_spawns[before:] if len(battle.pending_spawns) > before else []
            for unit in _units(battle, 0, "Barbarian"):
                born.setdefault(unit.id, (battle.tick, unit.entity.x, unit.entity.y))
        self.assertGreaterEqual(len(born), 3)
        ticks = sorted(t for t, _, _ in born.values())
        # HitSpeed 3000 ms between shots.
        self.assertEqual({b - a for a, b in zip(ticks, ticks[1:])}, {3000 // TICK_MS})
        # Each child is made on the target's point. On land the Golem's contact push
        # moves it in its first tick, so the point is read from the impact's queue.
        made = [(e[3], e[4]) for e in queued if e[2] == "Barbarian"]
        self.assertGreaterEqual(len(made), 3)
        self.assertTrue(all(point == (9000, 14500) for point in made), made)


class SuspiciousBushTest(unittest.TestCase):
    # Real game (card text and guides, e.g. Sportskeeda "Suspicious Bush in
    # Clash Royale: Ability, stats"): the bush is invisible to enemy troops and
    # buildings while it creeps to the nearest building, splash damage and
    # spells still hit it, and at the tower it breaks into two Bush Goblins.
    # Data: BuffWhenNotAttacking BushInvisibility (Invisible = true),
    # AllowAreaDmgWhenInvisible, TargetOnlyBuildings, Kamikaze.

    def test_no_tower_or_troop_targets_it_on_its_way_to_the_tower(self):
        battle = _battle(["SuspiciousBush"], ["Knight"])
        self.assertTrue(_play(battle, 0, "SuspiciousBush", 3500, 14000))
        battle._spawn(1, "Knight", 4500, 18000, deploy_ms=0)
        knight = battle.units[-1]
        knight.speed_config.speed = 0
        bush = _first(battle, 0, "SuspiciousBush")
        watchers = [u for u in battle.units if u.side == 1 and u.kind == "princess"]
        watchers.append(knight)
        for _ in range(400):
            battle.step()
            for unit in watchers:
                reference = unit.target.reference
                self.assertFalse(reference is not None and reference.entity is bush.entity)
            if bush.dead:
                break
        self.assertTrue(bush.dead)
        # It broke at the tower, not to a shot: two Bush Goblins beside it.
        self.assertGreater(bush.entity.y, 20000)
        for _ in range(30):
            battle.step()
        self.assertEqual(len(_units(battle, 0, "BushGoblin")), 2)

    def test_splash_aimed_at_another_troop_still_hits_it(self):
        battle = _battle(["SuspiciousBush"], ["Valkyrie"])
        battle._spawn(0, "SuspiciousBush", 9000, 8000, deploy_ms=0)
        bush = battle.units[-1]
        bush.speed_config.speed = 0
        battle._spawn(0, "Golem", 9000, 9000, deploy_ms=0)
        battle.units[-1].speed_config.speed = 0
        battle._spawn(1, "Valkyrie", 9000, 10400, deploy_ms=0)
        battle.units[-1].speed_config.speed = 0
        for _ in range(60):
            battle.step()
            if bush.dead:
                break
        self.assertTrue(bush.dead)

    def test_breaking_releases_two_bush_goblins_beside_it(self):
        battle = _battle(["SuspiciousBush"])
        battle._spawn(0, "SuspiciousBush", 9000, 8000, deploy_ms=0)
        bush = battle.units[-1]
        bush.speed_config.speed = 0
        battle.step()
        x, y = bush.entity.x, bush.entity.y
        bush.hp.hit_points = 0
        battle.step()
        self.assertTrue(bush.dead)
        died = battle.tick
        born = {}
        for _ in range(40):
            battle.step()
            for unit in _units(battle, 0, "BushGoblin"):
                born.setdefault(unit.id, (battle.tick - died, unit.entity.x, unit.entity.y,
                                          unit.entity.state))
        self.assertEqual(len(born), 2)
        spots = sorted((bx, by) for _, bx, by, _ in born.values())
        self.assertEqual(spots, [(x - 500, y), (x + 500, y)])
        delays = sorted(t * TICK_MS for t, _, _, _ in born.values())
        self.assertAlmostEqual(delays[0], 700, delta=100)
        self.assertAlmostEqual(delays[1], 750, delta=100)
        self.assertTrue(all(state == S.DEPLOYING for _, _, _, state in born.values()))


if __name__ == "__main__":
    unittest.main()
