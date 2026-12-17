# Spawner cadence, ported from crforge
#   core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java spawner()
#   core/src/main/java/org/crforge/core/battle/unit/CharacterSpawns.java liveSpawn()
# @ 1f4243c4aec474199ba83edc329b651686c350c6
# (https://github.com/voonhous/crforge)
#
# What the source does, per its own javadoc and spawner() at line 5777:
#   * the spawner's timer starts at the row's SpawnStartTime and loses
#     spawnRate()/2 - 50 ms without a buff - on every state visit that reaches
#     the block, from the end of the deploy; a stun (NO_SUMMON) holds it, and a
#     firing already due still fires. spawnRate() (BuffComponent:1039-1048)
#     keeps the largest spawn boost times what the largest slow leaves: Rage's
#     135 is 67 ms of a 50 ms tick, Freeze's -100 is a stun, Poison's and
#     Earthquake's 0 are neutral;
#   * at 0 or below it fires: one child when the row has a SpawnInterval, the
#     whole SpawnNumber at once when it has none;
#   * the next firing is the interval away within the wave, and the pause away
#     once spawnWaveMade reaches SpawnNumber (the wave is made);
#   * a limited row spends one firing per wave (spawnsLeft) and a row with
#     DestroyAtLimit leaves, through the tick's cleanup and with no death
#     handler, on its visit after the last;
#   * liveSpawn creates each child as CharacterEntity.spawned (walking at once,
#     with no deploy) unless the spawner's row sets SpawnCharacterWithDeploy, in
#     which case every child deploys for its own deploy time.
#
# What this port measures, now the same rule: the timer starts at the row's
# SpawnStartTime on the visit that ends the deploy (a 1000 ms deploy is visit
# 20), loses 50 ms (spawnRate()/2) per visit, fires at 0 or below and is set to
# max(timer + next, 1), carrying the overshoot. Both recordings confirm the
# carry: the TombstoneHero's skeletons land 1766, 1775 (+9), 1845, 1855 in
# real_ladder (test_hero_split_recording). Children are made inside the firing
# visit, so a child is first seen on the firing tick itself.
#
# Method: build the row's Unit directly with row_override so that resolve()'s
# aliases (GoblinHut -> GoblinHut_Rework, GoblinDrill -> GoblinDrillDig) cannot
# hide the spawner, place it on the side-0 half at (9000, 10000), walk the battle
# one 50 ms tick at a time and record the tick each new child id is first seen.
# The expected list in each assertion is computed from the row's own arithmetic
# below, and the measured list is pinned beside it. Every tick is 50 ms, so a
# Tombstone (1000 ms deploy, SpawnStartTime 0) fires on tick 20, and its 500 ms
# interval with the 50 ms overshoot carried puts the second Skeleton on tick 29.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, Unit
from crsim.card_data_all import CARDS, PROJECTILES

TICK_MS = 50
WINDOW_TICKS = 200      # 10 s
OWN_HALF = (9000, 10000)

# Every row that declares a spawner, with the value the engine resolves it to.
SUMMONER_ROWS = (
    # real game > crforge (2026-12): the Furnace card is now the troop
    # Furnace_rework (FireSpirits every 5000 ms from 1950 ms), a new
    # declared spawner row; was absent
    "BarbarianHut", "DarkWitch", "FirespiritHut", "Furnace_rework",
    "GoblinDrill", "GoblinGiant", "GoblinHut", "IceWizardHero", "IceWizardHeroFloatingCube", "MegaKnight",
    "PhoenixEgg", "PrinceTower_chess", "Ram", "SuperHogRider", "SuperMiniPekka",
    "SuperWitch", "Tombstone", "TombstoneHero", "Tombstone_Skeleton",
    "Tombstone_Skeleton_SK", "Witch",
)

# Rows whose first wave lands inside the 10 s window, pinned as measured.
# Re-pinned 2026-11-30 when the timer moved to crforge's rule (start at
# SpawnStartTime on the deploy-ending visit, carry the overshoot); every row
# equals expected_arrivals(). The old pins started the timer at the play tick.
ARRIVALS_10S = {
    "BarbarianHut": [20, 29, 39],
    "DarkWitch": [39, 39, 139, 139],
    "FirespiritHut": [20, 119],
    # real game > crforge (2026-12): new Furnace_rework troop row (1000 ms
    # deploy, SpawnStartTime 1950, pause 5000); was not pinned
    "Furnace_rework": [58, 158],
    "GoblinDrill": [39, 99, 159],
    # Was [20, 20]: spawner()'s due gate (CharacterEntity.java:5786) needs
    # interval + pause >= 1 and GoblinGiant has neither, so the block never
    # fires. Its SpearGoblinGiant riders are SpawnAttach children made by the
    # card play in crforge (not modelled by the port).
    "GoblinGiant": [],
    "GoblinHut": [20, 29, 39],
    # Same gate as Ram: since 70c8a2f the generator keeps the hero Ice Wizard's
    # SpawnCharacter (its floating cube, a SpawnAttach rider; real game: the hero
    # Ice Wizard carries an ice cube) with no interval and no pause.
    "IceWizardHero": [],
    # Was [105] with the client's 4300 ms; the 16.635.8 table's SpawnStartTime is
    # 3800 (generate_card_data TABLE_SPAWN_START_ROWS, 2026-12-01).
    "PhoenixEgg": [95],
    "PrinceTower_chess": [69],
    # Same gate as GoblinGiant: Ram has no interval and no pause (was [20]).
    "Ram": [],
    "SuperHogRider": [39, 119, 199],
    "SuperMiniPekka": [39, 99, 159],
    "SuperWitch": [39, 39, 39, 39, 139, 139, 139, 139],
    "Tombstone": [20, 29, 99, 109, 179, 189],
    "TombstoneHero": [20, 29, 99, 109, 179, 189],
    "Tombstone_Skeleton": [59, 69, 169, 179],
    "Tombstone_Skeleton_SK": [139, 139, 139],
    "Witch": [39, 39, 39, 39, 179, 179, 179, 179],
}


def expected_arrivals(row, ticks=WINDOW_TICKS):
    """The row's own arithmetic, as CharacterEntity.spawner() runs it.

    The timer is SpawnStartTime on the deploy-ending visit (visit
    ceil(deploy / 50), at least 1) and loses 50 ms per visit; at 0 or below it
    fires (one child with a SpawnInterval, the whole SpawnNumber without) and
    becomes max(timer + next, 1). Children are seen on the firing tick.
    """
    data = CARDS[row]
    number = data.get("spawn_number", 0) or 0
    interval = data.get("spawn_interval", 0) or 0
    pause = data.get("spawn_pause_time", 0) or 0
    limit = data.get("spawn_limit", 0) or 0
    deploy = data.get("deploy_time", 0) or 0
    timer = data.get("spawn_start_time", 0) or 0
    first_visit = max(1, -(-deploy // TICK_MS))
    out = []
    made = 0
    left = limit
    for step in range(first_visit, ticks + 1):
        # spawner()'s due gate (CharacterEntity.java:5786).
        due = (interval + pause >= 1) if left > 0 else (
            limit <= 0 and interval + pause > 0)
        if not due:
            break
        timer -= TICK_MS
        if timer > 0:
            continue
        count = number if not interval else 1
        out.extend([step] * count)
        if limit >= 1:
            left -= 1
        made += count
        if made >= number:
            made = 0
            following = pause
        else:
            following = interval
        timer = timer + following if timer + following > 1 else 1
    return out


def _inject(battle, row):
    data = CARDS[row]
    kind = "building" if data.get("is_building") else "troop"
    unit = Unit(battle, battle._new_id(), 0, kind, OWN_HALF[0], OWN_HALF[1],
                row, row_override=row)
    battle._register(unit)
    return unit


def _new_battle(row):
    battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
    return battle, _inject(battle, row)


def _track(battle, ticks, exclude=()):
    """{card: [tick, ...]} for every side-0 child id first seen, per tick.

    Units already on the board when tracking starts are not counted.
    """
    seen = {unit.id for unit in battle.units}
    created = {}
    for tick in range(ticks):
        battle.step()
        for unit in battle.units:
            if unit.side != 0 or unit.kind in ("king", "princess"):
                continue
            if unit.card in exclude or unit.id in seen:
                continue
            seen.add(unit.id)
            created.setdefault(unit.card, []).append(tick + 1)
    return created


class SpawnerCadenceTest(unittest.TestCase):
    """Each declared summoner's children arrive on its row's arithmetic."""

    def test_every_declared_summoner_is_measured(self):
        declared = {name for name, row in CARDS.items()
                    if row.get("spawn_character") and (row.get("spawn_number")
                                                       or row.get("spawn_interval")
                                                       or row.get("spawn_pause_time"))}
        # IceWizardHero names its floating cube since main 70c8a2f (the hero
        # form's own column), a declared but never-made child.
        self.assertEqual(declared, set(SUMMONER_ROWS) - {
            "IceWizardHeroFloatingCube", "MegaKnight"})
        for row in SUMMONER_ROWS:
            self.assertTrue(CARDS[row].get("spawn_number")
                            or CARDS[row].get("spawn_interval")
                            or CARDS[row].get("spawn_pause_time")
                            or CARDS[row].get("spawn_character"), row)

    def test_the_ten_second_arrivals_match_the_row_arithmetic(self):
        for row in SUMMONER_ROWS:
            child = CARDS[row].get("spawn_character")
            if not child or row == "IceWizardHero":
                continue
            with self.subTest(row=row):
                battle, _ = _new_battle(row)
                created = _track(battle, WINDOW_TICKS, exclude=(row,))
                measured = created.get(child, [])
                self.assertEqual(expected_arrivals(row), ARRIVALS_10S[row])
                self.assertEqual(measured, ARRIVALS_10S[row])

    def test_rows_without_a_spawn_child_never_fire(self):
        for row in ("IceWizardHero", "IceWizardHeroFloatingCube", "MegaKnight"):
            if row != "IceWizardHero":
                self.assertFalse(CARDS[row].get("spawn_character"), row)
            else:
                # The cube is an attached hero form, not a spawner child.
                self.assertEqual(CARDS[row]["spawn_character"], "IceWizardHeroFloatingCube")
            battle, _ = _new_battle(row)
            self.assertEqual(_track(battle, WINDOW_TICKS, exclude=(row,)), {}, row)


class SpawnerChildDeployTest(unittest.TestCase):
    """liveSpawn makes children walking at once unless the row says otherwise."""

    def _first_child(self, row):
        battle, parent = _new_battle(row)
        child = None
        for tick in range(WINDOW_TICKS):
            battle.step()
            kids = [u for u in battle.units
                    if u.side == 0 and u.kind not in ("king", "princess")
                    and u.card != row]
            if kids:
                child = kids[0]
                break
        return battle, parent, child, tick + 1

    def test_ordinary_spawner_children_are_made_walking_at_once(self):
        # SantaPresent and SuperMiniPekkaPancakes carry no hit points and a
        # 1000 ms deploy of their own; the port used to create each DEPLOYING for
        # 1000 ms, the very wait liveSpawn does not have.
        for row, card_name, tick in (("SuperHogRider", "SantaPresent", 39),
                                     ("SuperMiniPekka", "SuperMiniPekkaPancakes", 39)):
            self.assertFalse(CARDS[row].get("spawn_character_with_deploy"), row)
            battle, _, child, seen = self._first_child(row)
            self.assertEqual(seen, tick, row)
            self.assertEqual(child.card, card_name)
            self.assertEqual(child.deploy_countdown, 0, row)
            self.assertNotEqual(child.entity.state, S.DEPLOYING, row)
            self.assertEqual(child.entity.state, S.STANDING, row)

    def test_the_flagged_row_deploys_its_child_for_its_own_deploy_time(self):
        # PhoenixEgg is the only shipped spawner row that sets the flag. Its
        # PhoenixNoRespawn deploys 733 ms after it is made.
        flagged = {name for name, row in CARDS.items()
                   if row.get("spawn_character_with_deploy")}
        self.assertEqual(flagged, {"PhoenixEgg"})
        self.assertEqual(CARDS["PhoenixNoRespawn"]["deploy_time"], 733)
        battle, _, child, seen = self._first_child("PhoenixEgg")
        self.assertEqual(seen, 95)  # was 105 (4300 ms); the table's 3800 ms start
        self.assertEqual(child.card, "PhoenixNoRespawn")
        # The child is made inside the egg's firing visit on tick 95 and has
        # had no visit of its own yet, so its whole 733 ms deploy remains.
        self.assertEqual(child.deploy_countdown, 733)
        self.assertEqual(child.entity.state, S.DEPLOYING)


class SpawnerTimerTest(unittest.TestCase):
    """A stun holds the spawner's timer; a due firing still comes."""

    def test_a_stun_of_twenty_ticks_delays_every_wave_by_twenty_ticks(self):
        battle, unit = _new_battle("Tombstone")
        for _ in range(20):           # deploy ends and the first Skeleton fires
            battle.step()
        unit.stun_until_ms = battle.time_ms + 1000   # ticks 21-40
        created = _track(battle, WINDOW_TICKS - 20, exclude=("Tombstone",))
        # Unstunned the rest of the run is 29, 99, 109, 179, 189 (absolute);
        # held for 20 visits each is 20 ticks later: 49, 119, 129, 199, i.e.
        # 29, 99, 109, 179 counted from tick 20. A stun inside the deploy holds
        # nothing, because the timer does not run until the deploy ends.
        self.assertEqual(created, {"Skeleton": [29, 99, 109, 179]})

    def test_a_firing_already_due_still_fires_under_the_stun(self):
        battle, unit = _new_battle("Tombstone")
        for _ in range(28):           # fired at 20, 50 ms carried, 8 more visits
            battle.step()
        self.assertEqual(unit.spawn_elapsed, 450)
        # Branch-level probe of CharacterEntity.spawner()'s order: the timer is
        # held under the stun, but a timer already at its wait fires anyway.
        unit.spawn_elapsed = 500
        unit.stun_until_ms = battle.time_ms + 1000
        created = _track(battle, 2, exclude=("Tombstone",))
        # One child, made inside the firing visit on the first step.
        self.assertEqual(created, {"Skeleton": [1]})
        self.assertEqual(unit.spawn_elapsed, 0)   # no overshoot to carry


class SpawnerCloneChildTest(unittest.TestCase):
    """liveSpawn's cloneSpawn: a clone spawner's children are 1-HP clones."""

    def test_a_cloned_witchs_skeletons_are_clones(self):
        # CharacterSpawns.liveSpawn calls cloneSpawn(spawner, spawned)
        # (CharacterSpawns.java:232, 1738-1748): the child of a clone is marked
        # a clone after its deploy setup. The inline dispense dropped the
        # queue entry's clone flag, so these were full-HP non-clones.
        battle, witch = _new_battle("Witch")
        battle._mark_clone(witch)
        witch.hp.hit_points = witch.hp.maximum = 10 ** 9   # outlive the window
        created = _track(battle, 40, exclude=("Witch",))
        self.assertEqual(created, {"Skeleton": [39, 39, 39, 39]})
        kids = [u for u in battle.units if u.side == 0 and u.card == "Skeleton"]
        self.assertEqual(len(kids), 4)
        for kid in kids:
            self.assertTrue(kid.is_clone)
            self.assertTrue(kid.entity.clone)
            self.assertEqual((kid.hp.hit_points, kid.hp.maximum), (1, 1))

    def test_an_ordinary_spawners_children_are_not_clones(self):
        battle, _ = _new_battle("Witch")
        _track(battle, 40, exclude=("Witch",))
        kids = [u for u in battle.units if u.side == 0 and u.card == "Skeleton"]
        self.assertEqual(len(kids), 4)
        self.assertFalse(any(kid.is_clone for kid in kids))
        self.assertTrue(all(kid.hp.maximum > 1 for kid in kids))


class SpawnerLimitTest(unittest.TestCase):
    """SpawnLimit spends one firing and DestroyAtLimit removes the spawner."""

    def test_phoenix_egg_hatches_once_then_leaves(self):
        self.assertEqual(CARDS["PhoenixEgg"]["spawn_limit"], 1)
        self.assertTrue(CARDS["PhoenixEgg"]["destroy_at_limit"])
        battle, unit = _new_battle("PhoenixEgg")
        created = _track(battle, WINDOW_TICKS, exclude=("PhoenixEgg",))
        # Was [105]: the egg's start is the table's 3800 ms, not the client's 4300.
        self.assertEqual(created, {"PhoenixNoRespawn": [95]})
        self.assertEqual(unit.spawns_left, 0)
        self.assertTrue(unit.destroyed_at_limit)
        self.assertTrue(unit.removed)
        self.assertNotIn(unit, battle.units)


class RamRiderAliasTest(unittest.TestCase):
    """Ram's spawner block never fires: its rider is a SpawnAttach child."""

    def test_ram_spawner_is_never_due(self):
        # Was: one rider on tick 20 and spawn_done. crforge's spawner() due gate
        # (CharacterEntity.java:5786) needs interval + pause >= 1; Ram has
        # neither, so the block returns every visit. crforge makes the RamRider
        # as the card play sets Ram deploying (UnitData.spawnAttach; deploy()
        # refuses a SpawnAttach row placed directly), which the port does not
        # model, so no rider - and no RamRider -> Ram alias chain - appears.
        self.assertEqual(CARDS["Ram"]["spawn_number"], 1)
        self.assertEqual(CARDS["Ram"]["spawn_interval"], 0)
        self.assertEqual(CARDS["Ram"]["spawn_pause_time"], 0)
        self.assertTrue(CARDS["Ram"]["spawn_attach"])
        self.assertEqual(expected_arrivals("Ram"), [])
        battle, unit = _new_battle("Ram")
        self.assertEqual(_track(battle, WINDOW_TICKS, exclude=("Ram",)), {})
        self.assertEqual(unit.spawn_elapsed, 0)   # the timer never ran
        self.assertEqual(CARDS["RamRider"].get("spawn_character"), None)

    def test_goblin_giant_spawner_is_never_due(self):
        # Same gate: GoblinGiant (SpawnNumber 2, no interval, no pause) made
        # two SpearGoblinGiant on tick 20 before; crforge never fires it here.
        self.assertTrue(CARDS["GoblinGiant"]["spawn_attach"])
        battle, unit = _new_battle("GoblinGiant")
        self.assertEqual(_track(battle, WINDOW_TICKS, exclude=("GoblinGiant",)), {})
        self.assertEqual(unit.spawn_elapsed, 0)


class SpawnerBuffRateTest(unittest.TestCase):
    """The spawner's step is the unit's spawn rate, as spawnRate()/2 is.

    Ported from CharacterEntity.spawner() (spawnTimer -= getBuffs().spawnRate()
    / 2) and BuffComponent.spawnRate() (1039-1048) @
    1f4243c4aec474199ba83edc329b651686c350c6: the largest spawn boost times
    what the largest slow leaves, 1.35 under Rage, 0 under Freeze (a stun, so
    the timer is held) and 0 (neutral) under Poison and Earthquake.
    """

    POINT = (9000, 14500)

    def _witch(self, side, spell=None):
        battle = Battle()
        battle._spawn(side, "Witch", *self.POINT)
        witch = [u for u in battle.units
                 if u.card == "Witch" and u.side == side][-1]
        witch.hp.hit_points = 10 ** 9
        # Stand inside the zone for the whole run so the buff does not lapse by
        # walking out of it; the spawner keeps ticking.
        witch.movement_config = None
        if spell:
            battle.pending_spells.append(
                (0, 0, spell, self.POINT[0], self.POINT[1]))
        return battle, witch

    def _fires(self, battle, witch, steps=420, rage_every=None):
        previous = witch.spawn_elapsed
        fires = []
        for _ in range(steps):
            if rage_every and battle.time_ms and battle.time_ms % rage_every == 0:
                battle.pending_spells.append(
                    (battle.time_ms, 0, "Rage", self.POINT[0], self.POINT[1]))
            battle.step()
            if witch.spawn_elapsed < previous:
                fires.append((battle.time_ms, round(witch.attack_multiplier(), 4)))
            previous = witch.spawn_elapsed
        return fires

    def test_normal_witch_fires_every_7000(self):
        battle, witch = self._witch(1)
        # Deploy ends at 1000 ms; SpawnStartTime 1000 fires at visit 39
        # (1950 ms), then every SpawnPauseTime (7000 ms).
        self.assertEqual([f[0] for f in self._fires(battle, witch)],
                         [1950, 8950, 15950])

    def test_rage_steps_the_timer_at_67_and_fires_every_5250(self):
        # real game > crforge (2026-12): Rage is +30% (130), so the step is
        # 65 ms (50 * 130 // 100) and the raged pause 107/108 visits; method
        # name kept; was 67, x1.35 and fires [1700, 6950, 12150, 17400]
        battle, witch = self._witch(0, "Rage")
        for _ in range(20):           # the timer runs from the deploy-ending visit
            battle.step()
        self.assertEqual(witch.spawn_elapsed, 65)
        self.assertAlmostEqual(witch.attack_multiplier(), 1.30, places=4)
        battle, witch = self._witch(0, "Rage")
        # One cast lasts 4500 ms; keep it up for the whole run.
        fires = self._fires(battle, witch, rage_every=2000)
        # 1000 / 65 is 16 visits from tick 20 (1750 ms); then 7000 less the
        # carried overshoot, 107 or 108 visits (5350 or 5400 ms) at 65 a visit.
        self.assertEqual([f[0] for f in fires], [1750, 7150, 12500, 17900])
        self.assertEqual([f[1] for f in fires], [1.30, 1.30, 1.30, 1.30])

    def test_the_rate_is_crforges_integer_percent(self):
        # spawnRate() is divOrZero(keep(slow) * boost, 100) in integers. A -42
        # slow keeps 58: the step is 58 / 2 = 29. Read back from the stored
        # float, int(0.58 * 100) is 57 and the step was 28.
        self.assertEqual(int(0.58 * 100), 57)
        battle, witch = _new_battle("Witch")
        witch.apply_status("Slow42", 10 ** 9, 1.0, 0.58)
        self.assertEqual(witch.spawn_rate_percent(), 58)
        for _ in range(20):           # the timer runs from the deploy-ending visit
            battle.step()
        self.assertEqual(witch.spawn_elapsed, 29)
        # Boost and slow combine as keep * boost // 100: 135 * 58 // 100 = 78.
        witch.apply_status("Rage", 10 ** 9, 1.35, 1.35)
        self.assertEqual(witch.spawn_rate_percent(), 78)

    def test_poison_and_earthquake_are_neutral_to_the_spawner(self):
        for spell in ("Poison", "Earthquake"):
            battle, witch = self._witch(1, spell)
            self.assertEqual([f[0] for f in self._fires(battle, witch)],
                             [1950, 8950, 15950], spell)

    def test_freeze_holds_the_timer_for_the_stun(self):
        battle, witch = self._witch(1, "Freeze")
        # Freeze holds the timer until 3500 ms; its 1000 ms start then runs out
        # at 4500 ms, and every later wave follows at 7000 ms.
        # real game > crforge (2026-12): Freeze stun 3500 ms; was
        # [5000, 12000, 19000]
        self.assertEqual([f[0] for f in self._fires(battle, witch)],
                         [4500, 11500, 18500])


class RoyalDeliveryRecruitTest(unittest.TestCase):
    """Royal Delivery's Recruit is reachable only if its body is ever made."""

    def test_the_card_row_names_the_recruit_and_the_death_path_queues_it(self):
        self.assertEqual(CARDS["RoyalDelivery"]["death_spawn_character"], "Recruit")
        self.assertEqual(CARDS["RoyalDelivery"]["death_spawn_count"], 1)
        # The card itself is played as a projectile spell and _spawn returns
        # after launching it, so no body is made. A body built directly still
        # runs its death columns: the crate lands after its 2000 ms deploy, is a
        # dead token with no hit points, and its Recruit arrives on tick 41.
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        crate = Unit(battle, battle._new_id(), 0, "troop", OWN_HALF[0],
                     OWN_HALF[1], "RoyalDelivery", row_override="RoyalDelivery")
        battle._register(crate)
        self.assertTrue(battle._is_dead_token(crate))
        self.assertEqual(_track(battle, 60, exclude=("RoyalDelivery",)),
                         {"Recruit": [41]})

    def test_the_projectile_row_is_where_the_recruit_is_now_shipped(self):
        # The 16.635.8 projectile row carries its own spawn columns; the card
        # launches RoyalDeliveryProjectile, so a projectile's child spawn is the
        # entry point the Recruit would come from - not the death spawn the
        # engine already handles (see _impact, not part of this port).
        projectile = PROJECTILES["RoyalDeliveryProjectile"]
        self.assertTrue(projectile.get("spawn_character"))
        self.assertEqual(projectile.get("spawn_character_count"), 1)
        self.assertEqual(projectile.get("spawn_character_deploy_time"), 250)
        barrel = PROJECTILES["GoblinBarrelSpell"]
        self.assertIn("Goblin", barrel.get("spawn_character", ""))
        self.assertEqual(barrel.get("spawn_character_count"), 3)


if __name__ == "__main__":
    unittest.main()
