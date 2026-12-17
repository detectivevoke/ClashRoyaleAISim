"""Hunter volley, Fisherman hook, Phoenix egg: src/crsim/special_attacks.py.

the development notes sections 5.1-5.3. The four hooks of
the development notes are in battle.py; special_attacks_harness only holds
helpers that build a plain Battle and place units.

Real-game sources (src/crsim/data/real_game/real_game_stats.json):
  Hunter     - Fandom wiki "Hunter" (rev 2026-11-17) and the cards table (rev
               2026-11-29): 84 damage a bullet at level 11, 10 bullets, hit speed
               2.2 s, range 4, projectile range 6.5, projectile speed 550.
  Fisherman  - wiki "Fisherman" (rev 2026-11-14): Hook Time 1.3 sec, Hook Range
               3.5-7, Hook Projectile Speed 800, ground targets; 194 damage and
               870 HP at level 11, hit speed 1.3 s, melee range 1.2.
  Phoenix    - wiki "Phoenix" (rev 2026-11-01) and the cards table: 163 death
               damage, 1052 HP, egg 317 HP for 3.8 s at level 11.
  Recording  - src/crsim/tests/data/replays/real_ladder.jsonl.gz, a real ladder
               battle: a level-16 Phoenix (id 5000018) dies after frame 883.

All levels are 11 unless a test says otherwise; 50 ms ticks, 1000 units a tile.
"""

import gzip
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import special_attacks_harness as H  # noqa: E402

from crsim import special_attacks as SA  # noqa: E402
from crsim import state as S  # noqa: E402
from crsim.fixedmath import guarded_distance  # noqa: E402

REPLAY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "replays",
                      "real_ladder.jsonl.gz")

BULLET_11 = 84          # wiki: 84 a bullet at level 11 (33 base x 2.56)
FISHERMAN_HIT_11 = 194  # wiki: 194 at level 11
PHOENIX_DEATH_11 = 163  # wiki cards table "163 (Death)"
EGG_HP_11 = 317         # wiki cards table, Phoenix Egg
REBORN_HP_11 = 1052     # wiki: Phoenix 1052 HP


def _log(battle, kind):
    return [entry for entry in SA.state(battle).log if entry[1] == kind]


def _first_volley(battle):
    """(launch tick, total damage, hits) of the first volley the log shows."""
    launches = _log(battle, "bullet_launched")
    tick = launches[0][0]
    ids = {payload for t, _, payload in launches if t == tick}
    hits = [payload for _, _, payload in _log(battle, "bullet_hit") if payload[0] in ids]
    return tick, sum(h[2] for h in hits), len(hits)


def _hunter_vs(target, distance, ticks=40, seed=0x12345678):
    battle = H.battle(("Hunter",), (target,), seed=seed)
    hunter = H.spawn(battle, 0, "Hunter", 9000, 18000)
    victim = H.spawn(battle, 1, target, 9000, 18000 + distance, frozen=True)
    for _ in range(ticks):
        battle.step()
    return battle, hunter, victim


class TestShippedRows(unittest.TestCase):
    """The module reads the shipped 16.635.8 rows, not the generated tables."""

    def test_hunter_rows(self):
        hunter = SA.character("Hunter")
        bullet = SA.projectile("HunterProjectile")
        self.assertEqual(hunter["MultipleProjectiles"], 10)
        self.assertEqual(hunter["CustomFirstProjectile"], "HunterProjectile")
        self.assertEqual(hunter["AreaDamageRadius"], 70)
        self.assertEqual(bullet["Damage"], 33)
        self.assertEqual(bullet["Scatter"], "Line")
        self.assertEqual(bullet["Speed"], 550)            # wiki projectile speed 550
        self.assertEqual(bullet["ProjectileRange"], 6500)  # wiki projectile range 6.5
        self.assertEqual(SA._stat(33, 11, "HunterProjectile", 1), BULLET_11)

    def test_fisherman_rows_have_no_slow(self):
        """Conflict noted in CONTENT_PLAN 5.2: the wiki intro's 35 % slow is not in
        16.635.8 (the generated card_data_all still carries an older
        IceWizardSlowDown); the shipped FishermanProjectile has no TargetBuff."""
        hook = SA.projectile("FishermanProjectile")
        self.assertNotIn("TargetBuff", hook)
        self.assertNotIn("BuffTime", hook)
        self.assertEqual(hook["Speed"], 800)               # wiki Hook Projectile Speed
        fisherman = SA.character("Fisherman")
        self.assertEqual((fisherman["SpecialMinRange"], fisherman["SpecialRange"]),
                         (3500, 7000))                     # wiki Hook Range 3.5-7
        self.assertEqual(fisherman["SpecialLoadTime"], 1300)  # wiki Hook Time 1.3 sec

    def test_phoenix_rows(self):
        self.assertEqual(SA.character("Phoenix")["DeathSpawnProjectile"], "PhoenixFireball")
        egg = SA.character("PhoenixEgg")
        # The shipped start is 3800 (wiki "Spawn Speed 3.8 sec"); card_data_all has 4300.
        self.assertEqual(egg["SpawnStartTime"], 3800)
        self.assertEqual(egg["SpawnCharacter"], "PhoenixNoRespawn")
        self.assertEqual(SA._stat(64, 11, "PhoenixFireball", 1), PHOENIX_DEATH_11)
        self.assertEqual(SA._stat(124, 11, "PhoenixEgg", 2), EGG_HP_11)
        self.assertEqual(SA._stat(411, 11, "PhoenixNoRespawn", 2), REBORN_HP_11)


class TestHunterVolley(unittest.TestCase):

    def test_point_blank_knight_takes_all_ten_bullets(self):
        """Point blank every bullet lands: the registration pass, widened by
        ProjectileStartExtraRadius 650, covers the Knight at once."""
        battle, _, knight = _hunter_vs("Knight", 1600)
        tick, damage, hits = _first_volley(battle)
        self.assertEqual((hits, damage), (10, 10 * BULLET_11))
        self.assertEqual(knight.hp.maximum - H.hp(knight), 840)

    def test_damage_falls_with_range(self):
        """The Line scatter fans bullets k = 1..9 by (k+1)//2 steps of
        70 / 10 = 7 degrees about the line to the target, alternately left and
        right, so a farther Knight (radius 500, bullet body 300) catches fewer.
        Pinned per centre distance: bullets of the first volley that land."""
        expected = {1600: 10, 2500: 7, 3500: 5, 4500: 3, 5000: 3}
        for distance, bullets in expected.items():
            battle, _, _ = _hunter_vs("Knight", distance)
            _, damage, hits = _first_volley(battle)
            self.assertEqual(hits, bullets, distance)
            self.assertEqual(damage, bullets * BULLET_11, distance)

    def test_golem_at_one_and_a_half_tiles(self):
        """CONTENT_PLAN 5.1 test 1: a Golem at 1.5 tiles takes >= 8 x 84 and <= 840."""
        battle, _, golem = _hunter_vs("Golem", 1500, ticks=20)
        _, damage, hits = _first_volley(battle)
        self.assertGreaterEqual(damage, 8 * BULLET_11)
        self.assertLessEqual(damage, 840)
        self.assertEqual(hits, 10)

    def test_dark_prince_shield_takes_bullets_one_by_one(self):
        """Each bullet is its own hit: the 240 shield (shipped ShieldHitpoints 94,
        wiki 240 at level 11; the 2023 row's 150 gave 384) absorbs two whole
        bullets and the third (72 left, the overflow not carried, as for any
        shield hit); the other seven reach the hit points in the same volley."""
        battle, _, prince = _hunter_vs("DarkPrince", 1700, ticks=16)
        self.assertEqual(prince.hp.shield, 0)
        self.assertEqual(prince.hp.maximum - prince.hp.hit_points, 7 * BULLET_11)
        _, damage, hits = _first_volley(battle)
        self.assertEqual(hits, 10)

    def test_volley_period_is_hit_speed(self):
        battle, _, _ = _hunter_vs("Knight", 4500, ticks=110)
        ticks = sorted({t for t, _, _ in _log(battle, "bullet_launched")})
        self.assertEqual([b - a for a, b in zip(ticks, ticks[1:])], [44, 44])  # 2200 ms
        counts = [sum(1 for t, _, _ in _log(battle, "bullet_launched") if t == tick)
                  for tick in ticks]
        self.assertEqual(counts, [10, 10, 10])

    def test_deterministic_per_seed(self):
        first, _, _ = _hunter_vs("Knight", 3500, ticks=60, seed=7)
        again, _, _ = _hunter_vs("Knight", 3500, ticks=60, seed=7)
        self.assertEqual(SA.state(first).log, SA.state(again).log)
        self.assertEqual(first.random.state, again.random.state)

    def test_volley_draws_the_battle_random_in_order(self):
        """crforge ProjectileLauncher.launch: bullet 0 draws its RandomDelay; each
        further bullet draws its spread distance, then its delay: 19 draws."""
        from crsim.battle_random import BattleRandom
        battle = H.battle(("Hunter",), ("Knight",), seed=99)
        hunter = H.spawn(battle, 0, "Hunter", 9000, 18000)
        H.spawn(battle, 1, "Knight", 9000, 21500, frozen=True)
        while not _log(battle, "bullet_launched"):
            before = battle.random.state
            battle.step()
        mirror = BattleRandom(before)
        delays = [mirror.next(200)]
        for _ in range(9):
            mirror.next(53)
            delays.append(mirror.next(200))
        self.assertEqual(battle.random.state, mirror.state)
        self.assertTrue(all(0 <= d < 200 for d in delays))
        self.assertGreater(H.hp(hunter), 0)


class TestFishermanHook(unittest.TestCase):

    def _knight_at_five_tiles(self):
        battle = H.battle(("Fisherman",), ("Knight",))
        fisherman = H.spawn(battle, 0, "Fisherman", 9000, 18000)
        knight = H.spawn(battle, 1, "Knight", 9000, 23000)
        armed = None
        trace = []
        for _ in range(40):
            battle.step()
            if armed is None and fisherman.target.special_load_pending:
                armed = battle.tick
            trace.append((battle.tick, (fisherman.entity.x, fisherman.entity.y),
                          (knight.entity.x, knight.entity.y), knight.entity.state))
        return battle, fisherman, knight, armed, trace

    def test_hook_launches_after_the_hook_time(self):
        """Wiki Hook Time 1.3 sec: armed on the first targeting visit, the hook
        leaves 26 ticks (1300 ms) later."""
        battle, _, knight, armed, _ = self._knight_at_five_tiles()
        launched = _log(battle, "hook_launched")
        self.assertEqual(len(launched), 1)
        self.assertEqual(launched[0][2][2], knight.id)
        # armed during the step that left battle.tick == 1, i.e. tick 0
        self.assertEqual(launched[0][0] - (armed - 1), 26)

    def test_knight_is_pulled_to_melee(self):
        """The hook flies 800 a tick, turns at the Knight and comes back at
        DragBackSpeed 850 x max(Knight speed 60, 60) / 100 = 510 a tick, aimed
        DragMargin 200 plus both radii (1000) short of the Fisherman, who waits
        where he stands. The pull ends inside one step of that aim: the Knight
        stands within 1.2 tiles plus the radii, and the Fisherman melees at once."""
        battle, fisherman, knight, _, trace = self._knight_at_five_tiles()
        hooked = _log(battle, "hooked")[0][0]
        released = _log(battle, "hook_released")[0][0]
        self.assertEqual((_log(battle, "hook_launched")[0][0], hooked, released), (26, 30, 34))
        pulled = [row for row in trace if hooked < row[0] <= released + 1]
        steps = [guarded_distance(a[2][0] - b[2][0], a[2][1] - b[2][1])
                 for a, b in zip(pulled, pulled[1:])]
        self.assertEqual(steps, [0, 509, 509, 509])  # one 510 step a tick, truncated
        # The Fisherman did not move during the pull.
        self.assertEqual({row[1] for row in pulled}, {(9000, 18000)})
        gap = guarded_distance(fisherman.entity.x - knight.entity.x,
                               fisherman.entity.y - knight.entity.y)
        self.assertEqual(gap, 1666)
        self.assertLessEqual(gap, 1200 + 500 + 500)
        self.assertEqual(fisherman.entity.state, S.ATTACKING)

    def test_no_slow_and_no_stun_beyond_the_pull(self):
        battle, _, knight, _, _ = self._knight_at_five_tiles()
        self.assertEqual(knight.slow_multiplier, 1.0)
        self.assertEqual(knight.hit_speed_multiplier, 1.0)
        self.assertEqual(knight.stun_until_ms, 0)
        self.assertFalse(knight.target.visit_suspended)
        self.assertEqual(knight.entity.state, S.ATTACKING)

    def test_target_inside_hook_range_is_meleed(self):
        """A target 3 tiles away is inside SpecialMinRange: no hook; he walks up and
        hits 194 every 1.3 s."""
        battle = H.battle(("Fisherman",), ("Knight",))
        H.spawn(battle, 0, "Fisherman", 9000, 18000)
        knight = H.spawn(battle, 1, "Knight", 9000, 21000, frozen=True)
        drops, last = [], H.hp(knight)
        for _ in range(90):
            battle.step()
            if H.hp(knight) != last:
                drops.append((battle.tick, last - H.hp(knight)))
                last = H.hp(knight)
        self.assertEqual(_log(battle, "hook_launched"), [])
        self.assertEqual([d for _, d in drops], [FISHERMAN_HIT_11] * 3)
        self.assertEqual([b[0] - a[0] for a, b in zip(drops, drops[1:])], [26, 26])

    def test_hook_on_a_building_drags_the_fisherman(self):
        """A hook on a building stands; the Fisherman is dragged to it at
        DragSelfSpeed 450 a tick until within both radii (500 + 600); the Cannon
        does not move."""
        battle = H.battle(("Fisherman",), ("Cannon",))
        fisherman = H.spawn(battle, 0, "Fisherman", 9000, 18000)
        cannon = H.spawn(battle, 1, "Cannon", 9000, 23000)
        ys = []
        for _ in range(50):
            battle.step()
            ys.append((battle.tick, fisherman.entity.y, fisherman.entity.state))
        hooked = _log(battle, "hooked")
        self.assertEqual(hooked[0][2][1], cannon.id)
        self.assertEqual((cannon.entity.x, cannon.entity.y), (9000, 23000))
        dragged = [y for t, y, st in ys if st == S.FOLLOWING_REMOVED_BUILDING]
        self.assertEqual({b - a for a, b in zip(dragged, dragged[1:])}, {450})
        # The drag ends at 22050, 950 from the Cannon, inside both radii; once
        # the Fisherman is ATTACKING, the push pass (it runs in every state, as
        # crforge) moves him out of the Cannon's circle: 150, then the 1-unit
        # minimum push at contact, so he settles at 1101 (y 21899).
        gap = guarded_distance(fisherman.entity.x - 9000, fisherman.entity.y - 23000)
        self.assertEqual(gap, 1101)
        self.assertEqual(fisherman.entity.y, 21899)

    def test_air_target_is_never_hooked(self):
        """Ground targets only: a Minion 5 tiles away is not hooked (he may hook a
        ground building instead)."""
        battle = H.battle(("Fisherman",), ("Minion",))
        H.spawn(battle, 0, "Fisherman", 9000, 18000)
        minion = H.spawn(battle, 1, "Minion", 9000, 23000, frozen=True)
        for _ in range(80):
            battle.step()
        targets = [payload[2] for _, _, payload in _log(battle, "hook_launched")]
        self.assertNotIn(minion.id, targets)

    def test_hook_ends_when_the_fisherman_dies(self):
        battle = H.battle(("Fisherman",), ("Knight",))
        fisherman = H.spawn(battle, 0, "Fisherman", 9000, 18000)
        knight = H.spawn(battle, 1, "Knight", 9000, 23000)
        while not _log(battle, "hooked"):
            battle.step()
        battle.on_death(fisherman)
        battle.step()
        self.assertEqual(len(_log(battle, "hook_released")), 1)
        self.assertNotEqual(knight.entity.state, S.FOLLOWING_REMOVED)
        self.assertFalse(knight.target.visit_suspended)


class TestPhoenixEgg(unittest.TestCase):

    def test_death_fireball_damages_and_pushes(self):
        """A Knight beside the dying Phoenix takes 163 and is pushed 2000 (Pushback);
        one whose edge is outside Radius 2500 is untouched."""
        battle = H.battle(("Phoenix",), ("Knight",))
        phoenix = H.spawn(battle, 0, "Phoenix", 9000, 18000, frozen=True)
        near = H.spawn(battle, 1, "Knight", 9000, 19000, frozen=True)
        far = H.spawn(battle, 1, "Knight", 9000, 21000, frozen=True)
        battle.step()
        battle.on_death(phoenix)
        for _ in range(3):
            battle.step()
        self.assertEqual(near.hp.maximum - H.hp(near), PHOENIX_DEATH_11)
        self.assertEqual((near.entity.x, near.entity.y), (9000, 21000))
        self.assertEqual(H.hp(far), far.hp.maximum)

    def test_one_egg_with_its_hit_points(self):
        battle = H.battle(("Phoenix",), ("Knight",))
        phoenix = H.spawn(battle, 0, "Phoenix", 9000, 18000, frozen=True)
        battle.step()
        battle.on_death(phoenix)
        for _ in range(3):
            battle.step()
        eggs = [u for u in battle.units if u.row == "PhoenixEgg"]
        self.assertEqual(len(eggs), 1)
        self.assertEqual(H.hp(eggs[0]), EGG_HP_11)
        self.assertEqual((eggs[0].entity.x, eggs[0].entity.y), (9000, 18000))

    def _recorded_timeline(self):
        """Frames of the real ladder recording around the level-16 Phoenix's death."""
        out = {}
        with gzip.open(REPLAY, "rt") as handle:
            for line in handle:
                frame = json.loads(line)
                for e in frame["entities"]:
                    if e.get("row") in ("Phoenix", "PhoenixEgg", "PhoenixNoRespawn") \
                            and e["id"] in (5000018, 5000025, 5000026):
                        out.setdefault(e["id"], []).append((frame["tick"], e))
                if frame["tick"] > 980:
                    break
        return out

    def test_recording_timeline(self):
        """real_ladder: Phoenix 5000018 last seen in frame 883; egg 5000025 (507 HP =
        124 x 4.09, level 16) in frame 885 at the death point; PhoenixNoRespawn
        5000026 (1680 HP) deploying in frame 961, 1100 (egg 600 + child 500) toward
        the enemy; egg gone from frame 962; the reborn body MOVING from frame 976
        (DeployTime 733 -> 15 visits). Egg 885 -> hatch 961 is 76 ticks = 3800 ms,
        the shipped SpawnStartTime (not the generated 4300)."""
        rec = self._recorded_timeline()
        self.assertEqual(rec[5000018][-1][0], 883)
        egg_first, egg = rec[5000025][0]
        self.assertEqual((egg_first, egg["hp"], egg["x"], egg["y"]), (885, 507, 4125, 18434))
        self.assertEqual(rec[5000025][-1][0], 961)
        born, reborn = rec[5000026][0]
        self.assertEqual((born, reborn["hp"], reborn["x"], reborn["y"], reborn["state"]),
                         (961, 1680, 4125, 19534, S.DEPLOYING))
        walking = [t for t, e in rec[5000026] if e["state"] != S.DEPLOYING]
        self.assertEqual(walking[0], 976)

        # The same death in the engine, frame for frame relative to it.
        battle = H.battle(("Phoenix",), ("Knight",))
        phoenix = H.spawn(battle, 0, "Phoenix", 4125, 18434, frozen=True, level=16)
        for _ in range(5):
            battle.step()
        death = battle.tick       # the Phoenix dies in this step: absent from death + 1
        battle.on_death(phoenix)
        frames = {}
        for _ in range(100):
            battle.step()
            # Snapshots: (hit points, x, y, state, maximum) as the frame shows them.
            frames[battle.tick] = {
                u.row: (H.hp(u), u.entity.x, u.entity.y, u.entity.state, u.hp.maximum)
                for u in battle.units if u.row in ("PhoenixEgg", "PhoenixNoRespawn")}

        def offset(recorded):
            return death + (recorded - 883)

        self.assertNotIn("PhoenixEgg", frames[offset(884)])
        self.assertEqual(frames[offset(885)]["PhoenixEgg"][:3], (507, 4125, 18434))
        self.assertNotIn("PhoenixNoRespawn", frames[offset(960)])
        reborn_frame = frames[offset(961)]["PhoenixNoRespawn"]
        self.assertEqual((reborn_frame[4],) + reborn_frame[1:4],
                         (1680, 4125, 19534, S.DEPLOYING))
        self.assertIn("PhoenixEgg", frames[offset(961)])
        self.assertNotIn("PhoenixEgg", frames[offset(962)])
        states = {tick: f["PhoenixNoRespawn"][3] for tick, f in frames.items()
                  if "PhoenixNoRespawn" in f}
        self.assertEqual(states[offset(975)], S.DEPLOYING)
        self.assertNotEqual(states[offset(976)], S.DEPLOYING)

    def test_egg_hatches_at_level_11(self):
        battle = H.battle(("Phoenix",), ("Knight",))
        phoenix = H.spawn(battle, 0, "Phoenix", 9000, 17500, frozen=True)
        battle.step()
        battle.on_death(phoenix)
        for _ in range(80):
            battle.step()
        reborn = [u for u in battle.units if u.row == "PhoenixNoRespawn"]
        self.assertEqual(len(reborn), 1)
        self.assertEqual(reborn[0].hp.maximum, REBORN_HP_11)
        self.assertEqual([u for u in battle.units if u.row == "PhoenixEgg"], [])

    def test_reborn_phoenix_does_not_re_egg(self):
        battle = H.battle(("Phoenix",), ("Knight",))
        phoenix = H.spawn(battle, 0, "Phoenix", 9000, 17500, frozen=True)
        battle.step()
        battle.on_death(phoenix)
        for _ in range(80):
            battle.step()
        reborn = [u for u in battle.units if u.row == "PhoenixNoRespawn"][0]
        battle.on_death(reborn)
        for _ in range(10):
            battle.step()
        self.assertEqual(len(_log(battle, "death_projectile")), 1)
        self.assertEqual(len(_log(battle, "egg")), 1)
        self.assertEqual([u for u in battle.units
                          if u.row in ("PhoenixEgg", "PhoenixNoRespawn", "Phoenix")], [])

    def test_killing_the_egg_prevents_the_rebirth(self):
        battle = H.battle(("Phoenix",), ("Knight",))
        phoenix = H.spawn(battle, 0, "Phoenix", 9000, 17500, frozen=True)
        battle.step()
        battle.on_death(phoenix)
        for _ in range(40):
            battle.step()
        egg = [u for u in battle.units if u.row == "PhoenixEgg"][0]
        egg.hp.hit_points = 0
        for _ in range(60):
            battle.step()
        self.assertEqual([u for u in battle.units if u.row == "PhoenixNoRespawn"], [])
        self.assertEqual(_log(battle, "hatched"), [])

    def test_egg_refuses_characters_for_its_first_visits(self):
        """UntargetableWhenSpawned: crforge startSpawnImmunity, until the sixth visit."""
        from crsim.entity import GridEntity
        battle = H.battle(("Phoenix",), ("Knight",))
        phoenix = H.spawn(battle, 0, "Phoenix", 9000, 17500, frozen=True)
        battle.step()
        battle.on_death(phoenix)
        battle.step()
        battle.step()
        egg = [u for u in battle.units if u.row == "PhoenixEgg"][0]
        asker = GridEntity()
        from crsim.targeting import TYPE_CHARACTER
        asker.type = TYPE_CHARACTER
        self.assertFalse(egg.view.acceptance(asker, False))
        for _ in range(6):
            battle.step()
        self.assertTrue(egg.view.acceptance(asker, False))


class TestObservation(unittest.TestCase):
    """BattleState's entity view lists the module's projectiles in flight."""

    def test_volley_bullets_and_hook_are_observed(self):
        from crsim.battle_state import BattleState
        state = BattleState()
        battle = state.battle
        H.spawn(battle, 0, "Hunter", 9000, 18000)
        H.spawn(battle, 1, "Knight", 9000, 21500, frozen=True)
        H.spawn(battle, 0, "Fisherman", 3000, 18000)
        H.spawn(battle, 1, "Knight", 3000, 23000, frozen=True)
        seen = {}
        for _ in range(80):
            battle.step()
            state._sync()
            for view in state.entities.values():
                if view.is_projectile:
                    seen[view.card_name] = view.to_dict()
        self.assertIn("HunterProjectile", seen)
        self.assertIn("FishermanProjectile", seen)
        self.assertEqual(seen["HunterProjectile"]["type"], "projectile")
        self.assertEqual(seen["FishermanProjectile"]["player"], 0)

    def test_fireball_is_observed_on_the_death_tick(self):
        from crsim.battle_state import BattleState
        state = BattleState()
        battle = state.battle
        phoenix = H.spawn(battle, 0, "Phoenix", 9000, 17500, frozen=True)
        battle.on_death(phoenix)
        state._sync()
        names = [v.card_name for v in state.entities.values() if v.is_projectile]
        self.assertEqual(names, ["PhoenixFireball"])


class TestNoEffectWithoutContent(unittest.TestCase):
    """The hooks change nothing for a battle without these rows."""

    def _run(self, hook_rows):
        saved = SA.REGISTER_ROWS, SA.LAUNCH_ROWS, SA.DEATH_ROWS
        SA.REGISTER_ROWS, SA.LAUNCH_ROWS, SA.DEATH_ROWS = hook_rows
        try:
            battle = H.battle(("Musketeer", "Knight"), ("Knight", "Valkyrie"))
            H.spawn(battle, 0, "Musketeer", 9000, 12000)
            H.spawn(battle, 0, "Knight", 8000, 13000)
            H.spawn(battle, 1, "Knight", 9000, 20000)
            H.spawn(battle, 1, "Valkyrie", 10000, 21000)
            for _ in range(300):
                battle.step()
        finally:
            SA.REGISTER_ROWS, SA.LAUNCH_ROWS, SA.DEATH_ROWS = saved
        return battle, ([(u.id, u.row, u.entity.x, u.entity.y, H.hp(u), u.entity.state)
                         for u in battle.units], battle.random.state)

    def test_same_battle_with_and_without_hooks(self):
        hooked, with_hooks = self._run((SA.REGISTER_ROWS, SA.LAUNCH_ROWS, SA.DEATH_ROWS))
        _, without = self._run((frozenset(), frozenset(), frozenset()))
        self.assertEqual(with_hooks, without)
        # No row of these in play: the module never made its per-battle state.
        self.assertIsNone(hooked.special_attacks_state)

    def test_hook_row_sets_match_the_tables(self):
        self.assertEqual((SA.REGISTER_ROWS, SA.LAUNCH_ROWS, SA.DEATH_ROWS),
                         SA.hook_rows_from_tables())


if __name__ == "__main__":
    unittest.main()
