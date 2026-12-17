# Audit: summoner cards that declare spawned units but produce none, plus the
# death explosions and status effects that are missing in the engine.
#
# Method: play the card from hand at a legal tile (9000, 10000) for side 0, or
# inject the row directly with Battle._spawn, then walk the battle one 50 ms tick
# at a time and record every unit id that appears. "created" below is the set of
# child unit ids ever seen, so a child that later dies still counts.
#
# Measured (16.635.8 rows, level 11, 20 ticks = 1 s):
#
#   row                 declares (spawn)                    current behaviour
#   ------------------  ----------------------------------  -------------------------
#   Witch               4 Skeleton / 7000 ms               0 ever (spawn_interval=0)
#   DarkWitch           2 Bat / 5000 ms                    0 (1 Bat only on death)
#   SuperWitch          4 Skeleton / 5000 ms               0 (spawn_interval=0)
#   GoblinGiant         2 SpearGoblinGiant / 0 ms          0: never due (no interval,
#                                                           no pause; riders attach)
#   FirespiritHut       1 FireSpirits / 5000 ms            0 (1 only on death)
#   GoblinDrill         1 Goblin / 3000 ms                 0 (alias -> GoblinDrillDig)
#   BarbarianHut        3 Barbarian / 500 ms, pause 14 s   20, 29, 39, then 319
#   GoblinHut           3 SpearGoblin / 500 ms, pause 10 s 0 (alias -> GoblinHut_Rework)
#   Tombstone           2 Skeleton / 500 ms, pause 3.5 s   20, 29, then 99, 109
#   TombstoneHero       2 TombstoneHeroSkeleton           as Tombstone (not a card)
#   (2026-11-30: the spawner ticks are crforge's timer, from the deploy end with
#   the overshoot carried; the old 11/21/91 were the timer from the play tick.)
#
#   spell / building    declares                            current behaviour
#   ------------------  ----------------------------------  -------------------------
#   Graveyard           life 9500, spawn every 500 from 2200 15 Skeletons on the ring
#   GoblinBarrel        projectile GoblinBarrelSpell       3 Goblins at impact (19)
#   RoyalDelivery       projectile + death_spawn Recruit   projectile only, then 1
#                                                           DeliveryRecruit at impact
#                                                           (the projectile row's
#                                                           own spawn_character)
#   BarbarianLauncher   projectile BarbarianLauncher       fires, 0 Barbarians
#
#   death spawns        measured
#   ------------------  -----------------------------------------------------------
#   LavaHound           6 LavaPups        Golem            2 Golemite
#   Tombstone           4 Skeleton        ElixirGolem1     2 ElixirGolem2
#   BattleRam           2 Barbarian       SkeletonContainer 7 Skeleton
#   DarkWitch           1 Bat             SpearGoblinGiant 1 SpearGoblin
#   Balloon             1 BalloonBomb (count 0, a named character implies one)
#   GiantSkeleton       1 GiantSkeletonBomb, which blasts 334 over 3000 units
#   BombTower           1 BombTowerBomb, 105 over 3000 units
#   SkeletonBalloon     1 SkeletonContainerNew -> SkeletonContainer, 7 Skeletons
#
#   status              measured max stun_until_ms
#   ------------------  -----------------------------------------------------------
#   Zap / Freeze              0 (instant spell path never reads buff_time)
#   Lightning                 its bolts' ZapFreeze (500 ms) stuns
#   Snowball                  2500 (projectile path, Projectile.stun_ms works)
#   IceSpirits                1200 (unit projectile, same path)
#
# Every assertion is the *current* measured behaviour. Where the engine diverges
# from its own rows the test says BUG so a fix must update this file. No engine
# file was modified for these tests.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import CARDS, PROJECTILES, SPELLS, SPAWN_ALL, resolve

LEVEL = 11
# A tile centre (was (9000, 10000)): play_card places through deploy_mask, which
# snaps a play to its tile centre, so the old aim landed here anyway.
OWN_HALF = (9500, 10500)     # legal side-0 troop tile (rows 5-14 are deployable)
LAUNCH_TILE = (9000, 14000)  # in BarbarianLauncher's 11.5-tile range of a tower
SAFE_HALF = (9000, 22000)    # side-1 own half, no tower fire for ~20 s
NEUTRAL = (9000, 12000)      # side-0 half, used for a side-1 victim

# DECLARED is every CARDS row that declares a spawner. The key is the row, the
# value the resolve() target play_card/_spawn actually uses.
# real game > crforge (2026-12): the Furnace card is now the troop
# Furnace_rework (FireSpirits every 5000 ms from 1950 ms), a new declared
# spawner row; was absent
DECLARED_SUMMONERS = {
    "BarbarianHut", "DarkWitch", "FirespiritHut", "Furnace_rework",
    "GoblinDrill", "GoblinGiant",
    "GoblinHut", "IceWizardHero", "IceWizardHeroFloatingCube", "MegaKnight",
    "PhoenixEgg", "PrinceTower_chess", "Ram", "SuperHogRider", "SuperMiniPekka",
    "SuperWitch", "Tombstone", "TombstoneHero", "Tombstone_Skeleton",
    "Tombstone_Skeleton_SK", "Witch",
}

# Rows whose wave period lives in spawn_pause_time because spawn_interval is 0.
ZERO_INTERVAL_SUMMONERS = ["Witch", "DarkWitch", "SuperWitch", "GoblinGiant",
                           "FirespiritHut", "GoblinDrill", "PhoenixEgg", "Ram",
                           "SuperHogRider", "SuperMiniPekka", "PrinceTower_chess",
                           "Tombstone_Skeleton_SK"]


def _arm(battle, side, card):
    battle.sides[side].elixir = 100000
    battle.sides[side].hand.slots[0] = battle._deck_index(side, card)


def _track_new(battle, side, ticks, exclude=()):
    """Returns {card: [tick, ...]} for every child id first seen per tick."""
    seen = set()
    created = {}
    for tick in range(ticks):
        battle.step()
        for unit in battle.units:
            if unit.side != side or unit.kind in ("king", "princess"):
                continue
            if unit.card in exclude or unit.id in seen:
                continue
            seen.add(unit.id)
            created.setdefault(unit.card, []).append(tick + 1)
    return created


def _play(battle, side, card, point):
    _arm(battle, side, card)
    return battle.play_card(side, card, point[0], point[1])


def _new_battle(card, opponent="Skeleton"):
    return Battle(decks=((card,) * 8, (opponent,) * 8))


def _kill(battle, side, card, point):
    battle._spawn(side, card, point[0], point[1])
    unit = [u for u in battle.units if u.side == side][-1]
    battle.on_death(unit)
    return unit


class SpawnerDataTest(unittest.TestCase):
    """The shipped rows still declare what this audit measured."""

    def test_declared_summoner_rows_are_exactly_the_audit_set(self):
        declared = {name for name, row in CARDS.items()
                    if row.get("spawn_interval") or row.get("spawn_number")
                    or row.get("spawn_character") or row.get("spawn_pause_time")}
        self.assertEqual(declared, DECLARED_SUMMONERS)

    def test_every_zero_interval_row_has_a_child_and_a_period(self):
        for name in ZERO_INTERVAL_SUMMONERS:
            row = CARDS[name]
            self.assertEqual(row.get("spawn_interval"), 0, name)
            self.assertTrue(row.get("spawn_character"), name)
            self.assertGreaterEqual(row.get("spawn_number", 0), 1, name)
            # GoblinGiant/Ram carry spawn_pause_time 0: one burst, no repeat.
            self.assertGreaterEqual(row.get("spawn_pause_time", 0), 0, name)

    def test_some_summoner_rows_have_no_spawn_all_entry(self):
        # play_card falls back to one unit named after the card; for a summoner
        # that is correct, so a missing SPAWN_ALL entry is not the bug. The rows
        # that do have an entry map straight back to themselves.
        for name in ("Witch", "FirespiritHut", "GoblinDrill", "GoblinHut",
                     "BarbarianHut", "Tombstone"):
            self.assertNotIn(name, SPAWN_ALL)
        for name in ("DarkWitch", "SuperWitch", "GoblinGiant"):
            self.assertEqual(SPAWN_ALL[name]["children"], [(name, 1, 0)])


class ZeroIntervalSummonerTest(unittest.TestCase):
    """A row with spawn_interval == 0 but a spawn_pause_time still spawns.

    The branch used to require a non-zero spawn_interval, so Witch, DarkWitch,
    Goblin Giant, Ram and the huts were dead code. Its period lives in
    spawn_pause_time.
    """

    # GoblinGiant and Ram left these lists: with neither an interval nor a
    # pause, crforge's spawner() is never due (CharacterEntity.java:5786); their
    # riders are SpawnAttach children, made once with the body by riders.py
    # (attached riders), not by the spawner. See
    # test_no_interval_and_no_pause_never_fires.
    def test_zero_interval_summoners_spawn_their_children(self):
        for card in ("Witch", "DarkWitch", "SuperWitch",
                     "FirespiritHut", "SuperHogRider", "SuperMiniPekka"):
            if card not in CARDS or not CARDS[card].get("spawn_character"):
                continue
            battle = _new_battle(card)
            self.assertTrue(_play(battle, 0, card, OWN_HALF), card)
            created = _track_new(battle, 0, 400, exclude=(card,))
            self.assertNotEqual(created, {}, "%s spawned nothing" % (card,))

    def test_no_interval_and_no_pause_never_fires(self):
        for card in ("GoblinGiant", "Ram"):
            with self.subTest(card=card):
                battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
                battle._spawn(0, card, *OWN_HALF)
                unit = [u for u in battle.units if u.side == 0][-1]
                # The riders (riders.py) are made with the body, attached, before
                # the first step; the spawner itself must still never fire.
                riding = [u for u in battle.units if u.side == 0 and u.entity.attached]
                self.assertEqual(len(riding), {"GoblinGiant": 2, "Ram": 1}[card])
                created = _track_new(battle, 0, 160,
                                     exclude=(card,) + tuple(u.card for u in riding))
                self.assertEqual(created, {}, card)
                self.assertEqual(unit.spawn_elapsed, 0, card)

    def test_spawn_elapsed_advances_for_a_zero_interval_summoner(self):
        for card in ("Witch", "DarkWitch", "SuperWitch",
                     "FirespiritHut", "SuperHogRider", "SuperMiniPekka"):
            if card not in CARDS or not CARDS[card].get("spawn_character"):
                continue
            battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
            battle._spawn(0, card, *OWN_HALF)
            unit = [u for u in battle.units if u.side == 0][-1]
            created = _track_new(battle, 0, 160, exclude=(card,))
            # It fired at least once. A one-shot (no period and no pause) marks
            # itself done and leaves the timer at 0, so assert the spawn instead.
            self.assertNotEqual(created, {}, card)
            self.assertEqual(unit.spawn_child, CARDS[card]["spawn_character"])
            self.assertEqual(unit.spawn_count, CARDS[card]["spawn_number"])

    def test_the_witch_keeps_spawning_over_a_long_window(self):
        battle = _new_battle("Witch")
        self.assertTrue(_play(battle, 0, "Witch", OWN_HALF))
        created = _track_new(battle, 0, 1000, exclude=("Witch",))
        self.assertNotEqual(created, {})


class PositiveIntervalSpawnerTest(unittest.TestCase):
    """The spawner branch itself works when spawn_interval is non-zero."""

    def test_barbarian_hut_spawns_three_barbarians_per_burst(self):
        battle = _new_battle("BarbarianHut")
        self.assertTrue(_play(battle, 0, "BarbarianHut", OWN_HALF))
        created = _track_new(battle, 0, 320, exclude=("BarbarianHut",))
        # One child per spawn_interval (500 ms) inside a wave, then the pause.
        # Re-pinned (was [11, 21, 31, 311], the timer from the play tick):
        # crforge's spawner starts at SpawnStartTime 0 on the deploy-ending
        # visit 20 and carries the overshoot (max(timer + next, 1)): 20, then
        # +9 and +10 for the 500 ms interval, then 14000 ms later at 319,
        # equal to test_spawner_cadence.expected_arrivals("BarbarianHut").
        self.assertEqual(created, {"Barbarian": [20, 29, 39, 319]})

    def test_tombstone_spawns_two_skeletons_per_burst(self):
        battle = _new_battle("Tombstone")
        self.assertTrue(_play(battle, 0, "Tombstone", OWN_HALF))
        created = _track_new(battle, 0, 200, exclude=("Tombstone",))
        # Re-pinned (was [11, 21, 91, 101, 171, 181]): crforge's timer from the
        # deploy end with the overshoot carried, = expected_arrivals("Tombstone").
        self.assertEqual(created, {"Skeleton": [20, 29, 99, 109, 179, 189]})

    def test_tombstone_hero_row_spawns_when_injected(self):
        # TombstoneHero is a hero form, not a card (COSTS has no entry), so it is
        # injected directly; its spawner works.
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        battle._spawn(0, "TombstoneHero", *OWN_HALF)
        created = _track_new(battle, 0, 200, exclude=("TombstoneHero",))
        # Re-pinned (was [11, 21, 91, ...]): the same crforge timer as the
        # Tombstone; the recordings confirm 211/220 and 1766/1775.
        self.assertEqual(created, {"TombstoneHeroSkeleton": [20, 29, 99, 109, 179, 189]})


class AliasLossTest(unittest.TestCase):
    """resolve() rewrites GoblinHut/GoblinDrill onto rows without the spawner."""

    def test_goblin_drill_points_at_the_dig_morph_row(self):
        self.assertEqual(resolve("GoblinDrill"), "GoblinDrillDig")
        self.assertEqual(CARDS["GoblinDrill"]["spawn_character"], "Goblin")
        self.assertEqual(CARDS["GoblinDrill"]["spawn_number"], 1)
        dig = CARDS["GoblinDrillDig"]
        self.assertFalse(dig.get("spawn_character"))
        self.assertFalse(dig.get("spawn_number"))
        self.assertFalse(dig.get("death_spawn_character"))
        # spawn_pathfind_morph: Battle._morph_on_arrival makes the building.
        self.assertEqual(dig.get("spawn_pathfind_morph"), "GoblinDrill")

    def test_played_goblin_drill_digs_then_its_building_summons_goblins(self):
        # Re-pinned (was: the dig summoned nothing): the dig now morphs into the
        # GoblinDrill building on arrival (crforge CharacterSpawns.morph), whose
        # spawner releases a Goblin 1 s after its 1 s deploy and every 3 s on.
        battle = _new_battle("GoblinDrill")
        self.assertTrue(_play(battle, 0, "GoblinDrill", LAUNCH_TILE))
        created = _track_new(battle, 0, 240, exclude=("GoblinDrill",))
        ticks = created["Goblin"]
        self.assertEqual([b - a for a, b in zip(ticks, ticks[1:])], [60] * (len(ticks) - 1))
        dig = [u for u in battle.units if u.row == "GoblinDrillDig"]
        self.assertEqual(dig, [])
        built = [u for u in battle.units if u.side == 0 and u.row == "GoblinDrill"][-1]
        self.assertEqual(built.spawn_child, "Goblin")
        self.assertEqual(built.spawn_count, 1)

    def test_goblin_hut_rework_row_has_no_summoner_fields(self):
        self.assertEqual(resolve("GoblinHut"), "GoblinHut_Rework")
        rework = CARDS["GoblinHut_Rework"]
        self.assertEqual(rework.get("spawn_character"), "")
        self.assertEqual(rework.get("spawn_number"), 0)
        self.assertEqual(rework.get("spawn_interval"), 0)
        # The base row still declares the hut's real summons.
        self.assertEqual(CARDS["GoblinHut"]["spawn_character"], "SpearGoblin")
        self.assertEqual(CARDS["GoblinHut"]["spawn_number"], 3)
        battle = _new_battle("GoblinHut")
        self.assertTrue(_play(battle, 0, "GoblinHut", OWN_HALF))
        created = _track_new(battle, 0, 160, exclude=("GoblinHut",))
        self.assertEqual(created, {})
        unit = [u for u in battle.units if u.side == 0 and u.card == "GoblinHut"][-1]
        self.assertEqual(unit.row, "GoblinHut_Rework")
        self.assertFalse(unit.spawn_child)
        self.assertEqual(unit.spawn_count, 0)

    def test_unplayable_hero_rows_are_cost_99(self):
        for card in ("TombstoneHero", "PhoenixEgg", "PrinceTower_chess"):
            battle = _new_battle(card)
            self.assertFalse(_play(battle, 0, card, OWN_HALF), card)


class SpellSummonerTest(unittest.TestCase):
    """Spells that should summon are routed through the damage-only spell path."""

    def test_graveyard_carries_its_spawn_schedule(self):
        row = SPELLS["Graveyard"]
        self.assertNotIn("projectile", row)
        self.assertEqual(row["damage"], 0)
        # real game > crforge (2026-12): Graveyard is 9000 ms, 12 Skeletons
        # at a 567 ms cadence; was 9500 ms, 500 ms and 15 Skeletons
        self.assertEqual(row["life_duration"], 9000)
        self.assertEqual(row["spawn_character"], "Skeleton")
        self.assertEqual(row["spawn_interval"], 567)
        self.assertEqual(row["spawn_initial_delay"], 2200)
        battle = _new_battle("Graveyard")
        self.assertTrue(_play(battle, 0, "Graveyard", OWN_HALF))
        self.assertEqual(len(battle.pending_spells), 1)
        created = _track_new(battle, 0, 800)
        self.assertEqual(len(created.get("Skeleton", [])), 12)

    def test_goblin_barrel_lands_three_goblins(self):
        # Re-pinned (was "lands without goblins", names == {GoblinBarrelSpell}):
        # the impact now makes the projectile row's children
        # (ProjectileFlight.impact -> CharacterSpawns.impactSpawn, BarrelGoblin's
        # EXT Base Goblin), three Goblins seen on tick 20. Those Goblins draw
        # tower fire, so the projectiles are filtered to the side-0 play's own.
        battle = _new_battle("GoblinBarrel")
        self.assertTrue(_play(battle, 0, "GoblinBarrel", OWN_HALF))
        names = set()
        created = {}
        seen = set()
        for tick in range(200):
            battle.step()
            names.update(p.name for p in battle.projectiles
                         if getattr(p, "spell_card", None))
            for unit in battle.units:
                if (unit.side == 0 and unit.kind not in ("king", "princess")
                        and unit.id not in seen):
                    seen.add(unit.id)
                    created.setdefault(unit.card, []).append(tick + 1)
        self.assertEqual(names, {"GoblinBarrelSpell"})
        # Re-pinned 19 -> 20 (deploy mask): OWN_HALF moved to the tile centre
        # (9500, 10500), about 500 further from the King than (9000, 10000); main's
        # engine measures the same 19 at the old point and 20 at the new one.
        self.assertEqual(created, {"Goblin": [20, 20, 20]})

    def test_royal_delivery_creates_one_recruit_on_the_impact_tile(self):
        # The card row's death_spawn_character is still unreachable through
        # play_card; the card launches RoyalDeliveryProjectile, whose own row
        # names DeliveryRecruit. The impact makes one body at the played tile,
        # 547 HP, with the projectile row's 250 ms deploy countdown.
        self.assertEqual(CARDS["RoyalDelivery"]["death_spawn_character"], "Recruit")
        battle = _new_battle("RoyalDelivery")
        self.assertTrue(_play(battle, 0, "RoyalDelivery", OWN_HALF))
        # Re-pinned 2026-12-01 (projectile-mech): Royal Delivery waits its 3 s deploy (wiki Deploy Time 3 sec) before it lands
        # (the recruit appears on tick 61, was 3).
        created = _track_new(battle, 0, 61)
        self.assertEqual(created, {"DeliveryRecruit": [61]})
        recruits = [u for u in battle.units if u.card == "DeliveryRecruit"]
        self.assertEqual(len(recruits), 1)
        recruit = recruits[0]
        self.assertEqual((recruit.entity.x, recruit.entity.y), OWN_HALF)
        self.assertEqual(recruit.hp.hit_points, 547)
        # 250 ms in the projectile row, less the 50 ms tick the step already ran.
        self.assertEqual(recruit.deploy_countdown, 200)
        self.assertEqual(recruit.entity.state, 4)  # DEPLOYING
        self.assertFalse(getattr(recruit, "spawn_immune", False))

    def test_barbarian_launcher_projectiles_land_barbarians(self):
        # Re-pinned (was: projectiles but no Barbarians): a unit's projectile
        # now spawns its row's SpawnCharacter on impact, as a spell's does.
        battle = _new_battle("BarbarianLauncher")
        self.assertTrue(_play(battle, 0, "BarbarianLauncher", LAUNCH_TILE))
        names = set()
        barbarians = set()
        for _ in range(600):
            battle.step()
            names.update(p.name for p in battle.projectiles
                         if p.owner is not None and p.owner.side == 0)
            barbarians.update(u.id for u in battle.units
                              if u.side == 0 and u.row == "Barbarian")
        self.assertEqual(names, {"BarbarianLauncherProjectile"})
        self.assertGreaterEqual(len(barbarians), 1)


class WorkingDeathSpawnTest(unittest.TestCase):
    """Death spawns whose character row exists are queued and born."""

    def _death_children(self, card, ticks=35):
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        _kill(battle, 1, card, SAFE_HALF)
        return _track_new(battle, 1, ticks, exclude=(card,))

    def test_lava_hound_six_pups(self):
        self.assertEqual(self._death_children("LavaHound"),
                         {"LavaPups": [1, 1, 1, 1, 1, 1]})

    def test_golem_two_golemites(self):
        self.assertEqual(self._death_children("Golem"),
                         {"Golemite": [1, 1]})

    def test_tombstone_four_skeletons(self):
        self.assertEqual(self._death_children("Tombstone"),
                         {"Skeleton": [1, 1, 1, 1]})

    def test_battle_ram_two_barbarians_are_made_at_the_death_tick(self):
        # crforge makes every death child on the dying tick; the row's 1000 ms
        # death deploy time is a DEPLOYING countdown, so they are visible (and
        # targetable) from tick 1, not born on tick 21.
        self.assertEqual(self._death_children("BattleRam"),
                         {"Barbarian": [1, 1]})

    def test_elixir_golem_and_skeleton_container(self):
        self.assertEqual(self._death_children("ElixirGolem1"),
                         {"ElixirGolem2": [1, 1]})
        # The container is made at once too, and its seven Skeletons are made on
        # the tick it expires (it has no hitpoints), so both are seen on tick 1.
        self.assertEqual(self._death_children("SkeletonContainer"),
                         {"Skeleton": [1] * 7})

    def test_dark_witch_and_spear_goblin_giant_and_fire_spirit_hut(self):
        self.assertEqual(self._death_children("DarkWitch"), {"Bat": [1]})
        # death_spawn_deploy_time 700 is a deploy countdown after the child is
        # made, so it is seen at tick 1.
        self.assertEqual(self._death_children("SpearGoblinGiant"), {"SpearGoblin": [1]})
        # "FirespiritHut" now plays the reworked Furnace troop (REWORKED_ROWS),
        # which has no death spawn in the shipped table; it used to reach the
        # 2023 building, which dropped one FireSpirits on death.
        self.assertEqual(self._death_children("FirespiritHut"), {})


class BrokenDeathSpawnTest(unittest.TestCase):

    def test_balloon_drops_its_bomb(self):
        self.assertEqual(CARDS["Balloon"]["death_spawn_character"], "BalloonBomb")
        # The count is zero but a named death character now implies one of it.
        self.assertEqual(CARDS["Balloon"]["death_spawn_count"], 0)
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        _kill(battle, 1, "Balloon", SAFE_HALF)
        self.assertEqual(_track_new(battle, 1, 40, exclude=("Balloon",)), {"BalloonBomb": [1]})

    def test_giant_skeleton_bomb_explodes_when_it_lands(self):
        # AEO.GiantSkeletonExplosion first level (was the 2023 334); unscaled
        # until battle.py scales death damage (688 at level 11).
        self.assertEqual(CARDS["GiantSkeletonBomb"]["death_damage"], 269)
        self.assertEqual(CARDS["GiantSkeletonBomb"]["death_damage_radius"], 3000)
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        battle._spawn(0, "Knight", *NEUTRAL, wait_ms=200000)
        victim = [u for u in battle.units if u.side == 0 and u.card == "Knight"][-1]
        before = victim.hp.hit_points
        _kill(battle, 1, "GiantSkeleton", NEUTRAL)
        created = _track_new(battle, 1, 100, exclude=("GiantSkeleton",))
        self.assertIn("GiantSkeletonBomb", created)
        # Level-scaled since 2026-12-01 (data-shipped): 269 -> 688 at level 11.
        self.assertEqual(before - victim.hp.hit_points, 688)

    def test_bomb_tower_bomb_explodes_when_it_lands(self):
        battle = Battle(decks=(("Skeleton",) * 8, ("Skeleton",) * 8))
        battle._spawn(0, "Knight", *NEUTRAL, wait_ms=200000)
        victim = [u for u in battle.units if u.side == 0 and u.card == "Knight"][-1]
        before = victim.hp.hit_points
        _kill(battle, 1, "BombTower", NEUTRAL)
        created = _track_new(battle, 1, 100, exclude=("BombTower",))
        self.assertIn("BombTowerBomb", created)
        # AEO.BombTowerExplosion first level 87 (was the 2023 105), level-scaled
        # since 2026-12-01 (data-shipped): 222 at level 11 (wiki).
        self.assertEqual(before - victim.hp.hit_points, 222)

    def test_skeleton_balloon_death_releases_the_barrels_skeletons(self):
        self.assertEqual(CARDS["SkeletonBalloon"]["death_spawn_character"],
                         "SkeletonContainerNew")
        # crforge's row name resolves to the shipped building row.
        self.assertEqual(resolve("SkeletonContainerNew"), "SkeletonContainer")
        battle = Battle(decks=(("SkeletonBalloon",) * 8, ("Skeleton",) * 8))
        self.assertTrue(_play(battle, 0, "SkeletonBalloon", OWN_HALF))
        for _ in range(6):
            battle.step()
        balloon = [u for u in battle.units
                   if u.side == 0 and u.card == "SkeletonBalloon"][0]
        balloon.hp.hit_points = 0
        # It used to raise KeyError; now the container drops seven Skeletons. The
        # body keeps the name it was spawned with while its stats resolve through
        # the SkeletonContainer row.
        created = _track_new(battle, 0, 60, exclude=("SkeletonBalloon",))
        self.assertIn("SkeletonContainerNew", created)
        self.assertEqual(len(created.get("Skeleton", [])), 7)


class StatusEffectTest(unittest.TestCase):
    """Only Projectile.stun_ms is applied; the instant spell path ignores status."""

    def _stun(self, card, ticks=120):
        battle = Battle(decks=((card,) * 8, ("Knight",) * 8))
        _arm(battle, 0, card)
        battle._spawn(1, "Knight", *NEUTRAL, wait_ms=200000)
        target = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
        self.assertTrue(battle.play_card(0, card, NEUTRAL[0], NEUTRAL[1]))
        first = None
        for _ in range(ticks):
            battle.step()
            if first is None and target.stun_until_ms:
                first = (battle.time_ms, target.stun_until_ms)
        return target.stun_until_ms, first

    def test_instant_spells_apply_their_buff_time_as_a_stun(self):
        # Zap's row carries buff_time 500 and _tick_spells applies it; Freeze is
        # a 3500 ms freeze (its buff_data says -100 speed/hit speed), and
        # Lightning publishes no buff at all, so it only deals damage.
        for card in ("Zap", "Freeze", "Lightning"):
            self.assertNotIn("projectile", SPELLS[card])
        battle = Battle(decks=(("Zap",) * 8, ("Knight",) * 8))
        _arm(battle, 0, "Zap")
        battle._spawn(1, "Knight", *NEUTRAL, wait_ms=200000)
        target = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
        self.assertTrue(battle.play_card(0, "Zap", NEUTRAL[0], NEUTRAL[1]))
        played_at = battle.time_ms
        battle.step()  # the spell resolves on this tick
        self.assertEqual(target.stun_until_ms, played_at + 500)

        freeze = Battle(decks=(("Freeze",) * 8, ("Knight",) * 8))
        _arm(freeze, 0, "Freeze")
        freeze._spawn(1, "Knight", *NEUTRAL, wait_ms=200000)
        victim = [u for u in freeze.units if u.side == 1 and u.card == "Knight"][-1]
        before = victim.hp.hit_points
        played_at = freeze.time_ms
        self.assertTrue(freeze.play_card(0, "Freeze", NEUTRAL[0], NEUTRAL[1]))
        freeze.step()
        # real game > crforge (2026-12): Freeze stun 3500 ms; was 4000
        self.assertEqual(victim.stun_until_ms, played_at + 3500)
        self.assertGreater(victim.hp.hit_points, 0)
        self.assertLess(victim.hp.hit_points, before)

        # Re-pinned 2026-12-01 (projectile-mech): Lightning's own row has no
        # buff, but its bolts are LighningSpell projectiles whose ZapFreeze
        # stuns each struck target 500 ms. Real game: Lightning stuns (CR wiki).
        stun, first = self._stun("Lightning")
        self.assertIsNotNone(first)
        self.assertEqual(first[1] - first[0], 500 - 50)

    def test_zap_carries_a_buff_time(self):
        self.assertEqual(SPELLS["Zap"]["buff_time"], 500)
        # Freeze is a 3500 ms freeze; Lightning publishes no buff at all.
        # real game > crforge (2026-12): Freeze stun 3500 ms; was 4000
        self.assertEqual(SPELLS["Freeze"]["buff_time"], 3500)
        self.assertEqual(SPELLS["Freeze"]["buff"], "Freeze")
        self.assertEqual(SPELLS["Lightning"].get("buff_time", 0), 0)

    def test_snowball_projectile_slows_for_3000_ms(self):
        # Real game: Giant Snowball slows, it does not freeze (CR wiki "Giant
        # Snowball"). Its row's TargetBuff is IceWizardSlowDown, applied as a
        # buff, not a stun. real game > crforge (2026-12): the shipped
        # SnowballSpell BuffTime is 3000 and the wiki card page says "Slow
        # Duration 3 sec" (real_game_stats.json); was the 2023 row's 2500.
        self.assertEqual(PROJECTILES["SnowballSpell"]["buff_time"], 3000)
        self.assertEqual(PROJECTILES["SnowballSpell"]["target_buff"], "IceWizardSlowDown")
        stun, first = self._stun("Snowball")
        self.assertEqual(stun, 0)
        self.assertIsNone(first)
        battle = Battle(decks=(("Snowball",) * 8, ("Knight",) * 8))
        _arm(battle, 0, "Snowball")
        battle._spawn(1, "Knight", *NEUTRAL, wait_ms=200000)
        target = [u for u in battle.units if u.side == 1 and u.card == "Knight"][-1]
        self.assertTrue(battle.play_card(0, "Snowball", NEUTRAL[0], NEUTRAL[1]))
        slowed = None
        for _ in range(120):
            battle.step()
            if slowed is None and "IceWizardSlowDown" in target.status_buffs:
                slowed = battle.time_ms
                entry = target.status_buffs["IceWizardSlowDown"]
                # -30% since 2026-12-01: the shipped BUFF.IceWizardSlowDown (was
                # the 2023 -35%).
                self.assertAlmostEqual(entry[1], 0.70)
                self.assertGreaterEqual(entry[0] - slowed, 2950)
                self.assertLessEqual(entry[0] - slowed, 3000)
        self.assertIsNotNone(slowed)

    def test_ice_spirits_projectile_stuns_for_1100_ms(self):
        # real game > crforge (2026-12): Ice Spirit freeze 1100 ms; was 1200. The observed 1050 below is unchanged.
        self.assertEqual(PROJECTILES["IceSpiritsProjectile"]["buff_time"], 1100)
        stun, first = self._stun("IceSpirits")
        self.assertIsNotNone(first)
        applied = first[1] - first[0]
        # Measured 1050: the stun is stamped during the projectile tick but the
        # observation happens one or two tick boundaries later. (The freeze
        # stays on the stun path, for the curated row's buff_time 1100; the
        # shipped table says 1200 - left to the card-data owner.)
        self.assertEqual(applied, 1050)


if __name__ == "__main__":
    unittest.main()
