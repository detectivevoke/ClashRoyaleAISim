# Audit: death-spawn first-tick immunity, death-spawn collision, the Clone
# model, death-damage/death-spawn ordering and the shield/invisible death test.
#
# Method: spawn the row with Battle._spawn (or build the row's body directly for
# the bomb rows _spawn routes as a spell), freeze it and its towers, and step the
# battle at 50 ms. A death is driven through Battle.on_death when the exact
# position matters and through hp = 0 + the tick's cleanup when the tick cadence
# matters. A real Fireball is cast through play_card and the target is killed
# when the projectile is one or two ticks from its point, so the blast lands on
# the death tick or on the children's creation tick. Every number is the shipped
# 16.635.8 row, read from card_data_all, at level 11.
#
#   #   mechanic                         measured in this engine
#   --  -------------------------------  -------------------------------------
#   1   death-spawn immunity             a per-unit flag, not a global constant.
#                                        A Fireball that lands on the creation
#                                        tick leaves a Golemite at 1039 (the hit
#                                        is refused); one that lands on the death
#                                        tick also leaves 1039 (the child does
#                                        not exist yet). The flag clears on the
#                                        next tick, so a later hit lands.
#                                        crforge refuses every character and
#                                        every null-asker (spell) for 5 visits
#                                        (250 ms) after a death spawn.
#   2   radius-0 death spawn             all children at the death point; the
#                                        first visit leaves them 52-276 apart
#                                        (sum of radii 1000). crforge puts
#                                        several in front by parent+child
#                                        radius, a single child on the point.
#   2   ring death spawn                destination matches
#                                        SpawnPlacement.ring; with pushback the
#                                        child starts on the dying point and
#                                        flies 250/tick. 5 shipped rows ring
#                                        inside the dying parent's radius
#                                        (BattleRam 600 < 750+500, ...): the
#                                        parent is already removed.
#   3   Clone                          buff_data.clone is honoured: Clone /
#                                        GlobalClone / BoostClone make one clone
#                                        per own troop in the circle, at the
#                                        original's point, 1/1 HP, no shield,
#                                        spell level, is_clone set. Missing: the
#                                        pair moving apart, buff copy, clone
#                                        setup state, shield preservation,
#                                        ignore_clone, riders, and children of a
#                                        clone being clones. SkeletonKingGraveyard
#                                        (spawn_clones) spawns full-HP,
#                                        non-clone Skeletons.
#   4   ordering                       death damage lands before the children
#                                        exist; children are queued for the next
#                                        tick. Bomb+death spawn (RoyalDelivery's
#                                        body row) blasts the victim and makes a
#                                        full-HP Recruit afterwards. The card
#                                        path launches RoyalDeliveryProjectile,
#                                        whose impact makes one DeliveryRecruit
#                                        at the played tile. Chained and
#                                        same-creation-tick deaths terminate.
#   5   shield / invisible             shield is a buffer: damage lowers it
#                                        before hit points; death is HP < 1, not
#                                        shield < 1, so a unit at 0 HP dies with
#                                        500 shield left. A shipped shield row
#                                        seeds the body (DarkPrince 150 -> 384 at
#                                        level 11, Recruit 94 -> 240).
#                                        Invisibility is not modelled at all.
#
# Reference: crforge @ 1f4243c4aec474199ba83edc329b651686c350c6,
#   unit/BattleWorld.java:242 (DEATH_SPAWN_IMMUNE_FIRST_TICK),
#   unit/CharacterSpawns.java:805,1195,1275,1332 (startSpawnImmunity on death
#     spawns), unit/CharacterEntity.java:1017-1031,3125-3145 (the refusal),
#   pathfinding/state/EntityStateVisit.java:142-147,410-419 (5 visits / 250 ms),
#   battle/spawn/SpawnPlacement.java:50-245 (ring and in-front placement),
#   unit/EntityDeaths.java:397-398 (death damage then death spawn),
#   unit/CharacterEntity.java:1035-1052,1117-1147,1335 (clone shield, move
#     apart), unit/CharacterSpawns.java:1390-1432,1738-1748 (spawn_clones,
#     clone children), pathfinding/combat/DamageApplication.java (shield first).

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, Unit
from crsim.card_data_all import CARDS, SPELLS
from crsim.combat import DamageApplication, STANDARD_DAMAGE_QUERIES
from crsim.fixedmath import guarded_sum_of_squares, isqrt
from crsim.hit_points import HitPoints
from crsim.state import MOVING

POINT = (9000, 14500)
FIREBALL_DAMAGE = 688
# 268 since 2026-12: the shipped Common Log row (real game > crforge; the 2023
# row gave 614).
LOG_DAMAGE = 268


def _battle(card=None):
    """A battle with every tower silent, and optionally `card` in hand slot 0."""
    if card is None:
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(11, 11))
    else:
        battle = Battle(decks=((card,) + ("Knight",) * 7, ("Knight",) * 8),
                        levels=(11, 11))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
    for unit in list(battle.units):
        unit.hold_fire = True
        unit.activation_delay_ms = 10 ** 9
        unit.target.targeting_component_active = False
    return battle


def _place(battle, card, x=POINT[0], y=POINT[1], side=0, speed=None):
    """Spawn a card's body and put it straight into the walking state."""
    battle._spawn(side, card, x, y)
    unit = [u for u in battle.units if u.card == card][-1]
    unit.deploy_countdown = 0
    unit.wait_countdown = 0
    unit.entity.state = MOVING
    unit.spawn_count = 0  # switch the live spawner off
    unit.target.targeting_component_active = False
    if speed is not None:
        unit.speed_config.speed = speed
    return unit


def _token(battle, card, x=POINT[0], y=POINT[1], side=0):
    """A body for a row _spawn would route to the spell path (the bomb rows)."""
    unit = Unit(battle, battle._new_id(), side, "troop", x, y, card)
    battle._register(unit)
    unit.deploy_countdown = 0
    unit.wait_countdown = 0
    unit.entity.state = MOVING
    unit.target.targeting_component_active = False
    return unit


def _kill(unit):
    if unit.hp is not None:
        unit.hp.hit_points = 0
    else:
        unit.dead = True


def _counts(battle):
    """Units by card, with the six towers left out."""
    counts = {}
    for unit in battle.units:
        if unit.kind in ("king", "princess"):
            continue
        counts[unit.card] = counts.get(unit.card, 0) + 1
    return counts


def _ring(point, count, radius, turn=0):
    """Battle._queue_children's ring formula (SpawnPlacement.ring), in order."""
    def toward_zero(value):
        return (value + 1023) >> 10 if value < 0 else value >> 10
    from crsim.fixedmath import sine1024
    return [
        (point[0] + toward_zero(sine1024((count - 1 - index) * 360 // count + turn + 90)
                                * radius),
         point[1] + toward_zero(sine1024((count - 1 - index) * 360 // count + turn)
                                * radius))
        for index in range(count)
    ]


def _fireball(battle):
    return next((p for p in battle.projectiles if p.name == "FireballSpell"), None)


def _fireball_then_kill(battle, target, when):
    """Cast a Fireball and kill `target` so the blast lands on the death tick
    (`when='death'`) or on the children's creation tick (`when='creation'`)."""
    battle.play_card(0, "Fireball", *POINT)
    for _ in range(40):
        projectile = _fireball(battle)
        if projectile is not None:
            remaining = isqrt(guarded_sum_of_squares(
                projectile.target_x - projectile.x,
                projectile.target_y - projectile.y))
            if when == "death" and remaining <= projectile.speed:
                _kill(target)
                return projectile
            if when == "creation" and projectile.speed < remaining <= 2 * projectile.speed:
                _kill(target)
                return projectile
        battle.step()
    raise AssertionError("the Fireball never reached its impact window")


class DeathSpawnFirstTickImmunityTest(unittest.TestCase):
    def test_first_tick_immunity_is_a_per_child_flag_not_a_global_constant(self):
        # The immunity is a per-unit flag set by the death-spawn queue, not
        # crforge's global constant: a directly placed body carries no flag, a
        # death spawn's child does, and the cleanup clears it on the next tick.
        import crsim.battle as battle_module
        self.assertFalse(hasattr(battle_module, "DEATH_SPAWN_IMMUNE_FIRST_TICK"))
        battle = _battle()
        golem = _place(battle, "Golem", side=1)
        self.assertFalse(getattr(golem, "spawn_immune", False))

        battle = _battle()
        hound = _place(battle, "LavaHound", side=1)
        battle.on_death(hound)
        battle.step()
        pups = [u for u in battle.units if u.card == "LavaPups"]
        self.assertEqual(len(pups), 6)
        self.assertEqual([u.spawn_immune for u in pups], [True] * 6)
        battle.step()
        self.assertEqual([u.spawn_immune for u in pups], [False] * 6)

    def test_a_fireball_on_the_death_tick_leaves_the_golemites_at_full_hp(self):
        # The blast lands in the death tick; the children are queued for the
        # next tick, so they are absent from the area and keep 1039 each.
        battle = _battle("Fireball")
        golem = _place(battle, "Golem", side=1, speed=0)
        _fireball_then_kill(battle, golem, "death")
        battle.step()
        battle.step()
        golemites = [u for u in battle.units if u.card == "Golemite"]
        self.assertEqual(len(golemites), 2)
        self.assertEqual([u.hp.hit_points for u in golemites], [1039, 1039])
        self.assertEqual(_fireball(battle), None)

    def test_a_fireball_on_the_creation_tick_is_refused_by_the_death_spawned_golemites(self):
        # The same Fireball (688) over the same point, landing on the tick the
        # children are created, is refused: 1039 stays 1039. The flag clears on
        # the next tick, so the immunity is not permanent.
        battle = _battle("Fireball")
        golem = _place(battle, "Golem", side=1, speed=0)
        _fireball_then_kill(battle, golem, "creation")
        battle.step()
        battle.step()
        golemites = [u for u in battle.units if u.card == "Golemite"]
        self.assertEqual(len(golemites), 2)
        self.assertEqual([u.hp.hit_points for u in golemites], [1039, 1039])
        self.assertEqual([u.spawn_immune for u in golemites], [True, True])
        self.assertEqual(1039 - FIREBALL_DAMAGE, 351)
        self.assertIsNone(_fireball(battle))
        battle.step()
        self.assertEqual([u.spawn_immune for u in golemites], [False, False])

    def test_the_log_is_refused_by_the_four_tombstone_skeletons_on_their_creation_tick(self):
        # The Log (268) rolls over the Tombstone and kills it; the four
        # Skeletons are created on the next tick while the Log still covers the
        # point. Each refuses the hit on its creation tick, so all four survive
        # at 81 HP. The four new ids prove they were created. The flag clears on
        # the next tick, by which time the Log has rolled past.
        battle = _battle("Log")
        # The Log is cast first, then the Tombstone stands at POINT: the Log
        # deploys like a troop (deploy_mask.SPELL_OWN_SIDE, the real game), so
        # an enemy building already there closes its 3x3 footprint (cols 7..9,
        # rows 13..15) and would move the cast off its tile centre (9500,
        # 13500), where it always landed.  Nothing spawns before the first
        # step, so the scenario is the same: an opponent's Tombstone dropped
        # as the Log is cast.
        self.assertTrue(battle.play_card(0, "Log", 9000, 13500))
        self.assertEqual(tuple(battle.plays[-1][3:5]), (9500, 13500))
        tombstone = _place(battle, "Tombstone", side=1, speed=0)
        self.assertEqual(tombstone.hp.hit_points, 529)
        # The real 268 Log no longer one-shots a 529-HP Tombstone (the 2023
        # 614 row did), so the Tombstone starts damaged to keep the scenario.
        tombstone.hp.hit_points = 200

        battle.step()  # the Log reaches and kills the Tombstone
        self.assertFalse([u for u in battle.units if u.card == "Tombstone"])
        queued = [p[2] for p in battle.pending_spawns]
        self.assertEqual(queued, ["Skeleton"] * 4)

        ids_before = battle.next_id
        battle.step()  # the four Skeletons are created; the Log's hit is refused
        self.assertEqual(battle.next_id - ids_before, 4)
        self.assertEqual(battle.pending_spawns, [])
        skeletons = [u for u in battle.units if u.card == "Skeleton"]
        self.assertEqual(len(skeletons), 4)
        self.assertEqual([u.hp.hit_points for u in skeletons], [81] * 4)
        self.assertEqual([u.spawn_immune for u in skeletons], [True] * 4)
        battle.step()
        self.assertEqual([u.spawn_immune for u in skeletons], [False] * 4)
        self.assertEqual([u.hp.hit_points for u in skeletons], [81] * 4)
        self.assertGreater(LOG_DAMAGE, 81)


class DeathSpawnCollisionTest(unittest.TestCase):
    def test_radius_zero_children_all_start_on_the_point_then_push_apart(self):
        # Tombstone publishes four Skeletons at radius 0. All four are queued
        # at the dying point, exactly; the first visit separates them only a
        # little (43-250 apart against 1000 of summed radii).
        battle = _battle()
        tombstone = _place(battle, "Tombstone", side=1)
        battle.on_death(tombstone)
        queued = [(p[3], p[4]) for p in battle.pending_spawns]
        self.assertEqual(queued, [POINT] * 4)

        battle.step()
        skeletons = [u for u in battle.units if u.card == "Skeleton"]
        self.assertEqual(len(skeletons), 4)
        positions = [(u.entity.x, u.entity.y) for u in skeletons]
        self.assertEqual(sorted(positions),
                         [(8955, 14468), (9012, 14482), (9026, 14681), (9045, 14729)])
        separations = [
            math.dist(positions[i], positions[j])
            for i in range(4) for j in range(i + 1, 4)]
        self.assertGreater(min(separations), 0)
        self.assertLess(max(separations), 1000)  # still overlapping every pair
        self.assertEqual([u.hp.hit_points for u in skeletons], [81] * 4)

    def test_a_ring_child_starts_on_the_dying_point_and_flies_to_the_ring(self):
        # LavaHound: six LavaPups, ring 2500, pushback true. The destinations
        # are SpawnPlacement.ring exactly; the parent's radius plus the pup's is
        # 750 + 450 = 1200, so the destination ring is outside the parent. The
        # children themselves start on the point (flyBackFrom) and reach only
        # 141-363 away on the first tick.
        battle = _battle()
        hound = _place(battle, "LavaHound", side=1)
        battle.on_death(hound)
        queued = [(p[3], p[4]) for p in battle.pending_spawns]
        self.assertEqual(queued, _ring(POINT, 6, 2500))
        self.assertGreater(2500, 750 + 450)
        self.assertEqual([p[8] for p in battle.pending_spawns], [POINT] * 6)

        battle.step()
        pups = [u for u in battle.units if u.card == "LavaPups"]
        self.assertEqual(len(pups), 6)
        positions = [(u.entity.x, u.entity.y) for u in pups]
        self.assertEqual(sorted(positions),
                         [(8750, 14650), (8846, 14432), (8928, 14856),
                          (9125, 14435), (9189, 14737), (9277, 14416)])
        distances = [math.dist(position, POINT) for position in positions]
        self.assertGreaterEqual(min(distances), 100)
        self.assertLessEqual(max(distances), 400)

    def test_the_shipped_rings_land_outside_the_parent_except_five_rows(self):
        # The destination ring vs the parent's and child's radii, for every
        # shipped death spawn with a radius. The parent is removed in the
        # cleanup of the death tick, so an inside ring is never a living parent.
        inside = set()
        for name, row in CARDS.items():
            radius = row.get("death_spawn_radius", 0) or 0
            child = row.get("death_spawn_character")
            if not child or not radius:
                continue
            child_row = CARDS.get(child) or CARDS.get(
                {"SkeletonContainerNew": "SkeletonContainer"}.get(child, child), {})
            parent_radius = row.get("collision_radius", 0) or 0
            child_radius = child_row.get("collision_radius", 0) or 0
            count = row.get("death_spawn_count", 0) or 0
            if radius < parent_radius + child_radius:
                inside.add(name)
            if count > 1:
                # Ring neighbours do not overlap each other (GoblinDrill's
                # two Goblins are exactly tangent: 1000 against 500 + 500).
                spacing = 2 * radius * math.sin(math.pi / count)
                self.assertGreaterEqual(round(spacing), 2 * child_radius)
        self.assertEqual(inside, {"BattleRam", "DarkWitch", "ElixirGolem1",
                                  "ElixirGolem2", "GoblinDrill"})

    def test_battle_ram_places_two_barbarians_600_from_a_750_radius_parent(self):
        # The Ring is 600 but the parent is 750 wide: the destination is inside
        # the dying parent's circle. The parent is already gone when the
        # children are first visited, and both children deploy for 1000 ms.
        battle = _battle()
        ram = _place(battle, "BattleRam", side=1)
        battle.on_death(ram)
        queued = [(p[2], p[3], p[4], p[7]) for p in battle.pending_spawns]
        self.assertEqual(queued, [("Barbarian", 9600, 14500, 1000),
                                  ("Barbarian", 8400, 14500, 1000)])
        self.assertLess(600, 750 + 500)
        battle.step()
        self.assertFalse([u for u in battle.units if u.card == "BattleRam"])
        barbarians = [u for u in battle.units if u.card == "Barbarian"]
        self.assertEqual([(u.entity.x, u.entity.y) for u in barbarians],
                         [(9600, 14500), (8400, 14500)])
        self.assertEqual([u.entity.state for u in barbarians], [4, 4])
        self.assertEqual([u.hp.hit_points for u in barbarians], [716, 716])


class CloneModelTest(unittest.TestCase):
    def test_the_clone_card_is_expressible_and_makes_one_clone_per_own_troop(self):
        battle = _battle("Clone")
        knight = _place(battle, "Knight", 9000, 14500)
        musketeer = _place(battle, "Musketeer", 9500, 14500)
        enemy = _place(battle, "Knight", 9000, 25000, side=1)
        knight_hp = knight.hp.hit_points
        self.assertTrue(battle.play_card(0, "Clone", 9200, 14500))
        battle.step()
        clones = [u for u in battle.units if u.is_clone]
        self.assertEqual([c.card for c in clones], ["Knight", "Musketeer"])
        for clone in clones:
            self.assertEqual((clone.hp.hit_points, clone.hp.maximum), (1, 1))
            self.assertEqual(clone.hp.shield, 0)
            self.assertEqual(clone.level, 11)
            self.assertEqual(clone.side, 0)
        self.assertFalse(enemy.is_clone)
        self.assertEqual(knight.hp.hit_points, knight_hp)
        self.assertEqual(battle.zones, [])

    def test_a_clone_starts_on_the_original_point_and_the_pair_does_not_move_apart(self):
        # crforge makeClone starts the clone on the point and then moves the
        # clone one way and the original the other for 500 ms
        # (CLONE_MOVE_PARENT). Here the clone is placed on the point and the
        # original is left where it was; after a tick only the clone's ordinary
        # walk (90 in this lane) separates them.
        battle = _battle()
        knight = _place(battle, "Knight", 9000, 14500, speed=0)
        musketeer = _place(battle, "Musketeer", 9500, 14500, speed=0)
        battle._clone_zone(0, 9200, 14500, SPELLS["Clone"], 11, "Epic")
        clones = [u for u in battle.units if u.is_clone]
        self.assertEqual([(c.entity.x, c.entity.y) for c in clones],
                         [(knight.entity.x, knight.entity.y),
                          (musketeer.entity.x, musketeer.entity.y)])
        # Hold the ordinary walk and the push out of the measurement: a
        # move-apart run would still displace a clone and its original.
        for unit in (knight, musketeer):
            unit.entity.collision_radius = 0
        for clone in clones:
            clone.speed_config.speed = 0
            clone.entity.collision_radius = 0
        battle.step()
        self.assertEqual((knight.entity.x, knight.entity.y), (9000, 14500))
        self.assertEqual((musketeer.entity.x, musketeer.entity.y), (9500, 14500))
        self.assertEqual(sorted((c.entity.x, c.entity.y) for c in clones),
                         [(9000, 14500), (9500, 14500)])

    def test_a_clone_copies_no_buff_and_keeps_no_shield(self):
        # crforge copies every buff onto the clone and preserves one shield
        # (CLONE_PRESERVE_SHIELD true); this engine copies neither.
        battle = _battle()
        knight = _place(battle, "Knight", 9000, 14500)
        knight.hp.shield = 50
        knight.hp.shield_maximum = 50
        knight.apply_status("Rage", battle.time_ms + 2000, 1.35, 1.0)
        battle._clone_zone(0, 9000, 14500, SPELLS["Clone"], 11, "Epic")
        clone = [u for u in battle.units if u.is_clone][0]
        self.assertEqual(clone.hp.shield, 0)
        self.assertEqual(clone.hp.shield_maximum, 0)
        self.assertEqual(clone.status_buffs, {})
        self.assertEqual(clone.attack_multiplier(), 1.0)
        self.assertEqual(knight.hp.shield, 50)
        self.assertEqual(list(knight.status_buffs), ["Rage"])

    def test_globalclone_and_boostclone_share_the_buff_data_clone_gate(self):
        self.assertEqual(
            {k for k, v in SPELLS.items() if (v.get("buff_data") or {}).get("clone")},
            {"BoostClone", "Clone", "GlobalClone"})
        self.assertEqual({k for k, v in SPELLS.items() if v.get("clone")},
                         {"Clone", "GlobalClone"})
        self.assertFalse(SPELLS["BoostClone"]["clone"])
        self.assertTrue(SPELLS["BoostClone"]["buff_data"]["clone"])
        self.assertEqual(SPELLS["GlobalClone"]["radius"], 30000)

        global_battle = _battle()
        _place(global_battle, "Knight", 2000, 8000)
        _place(global_battle, "Archer", 15000, 20000)
        global_battle.pending_spells.append(
            (global_battle.time_ms, 0, "GlobalClone", 9000, 14500))
        global_battle.step()
        self.assertEqual(sorted(c.card for c in global_battle.units if c.is_clone),
                         ["Archer", "Knight"])

        boost_battle = _battle()
        _place(boost_battle, "Knight", 9000, 14500)
        boost_battle.pending_spells.append(
            (boost_battle.time_ms, 0, "BoostClone", 9000, 14500))
        boost_battle.step()
        self.assertEqual([(c.card, c.hp.hit_points)
                          for c in boost_battle.units if c.is_clone],
                         [("Knight", 1)])

    def test_skeleton_king_graveyard_spawn_clones_is_honoured(self):
        # The area effect row publishes SpawnClones true; the areaSpawn path
        # marks every child a clone: 1 HP of 1, no shield, both clone flags.
        self.assertTrue(SPELLS["SkeletonKingGraveyard"]["spawn_clones"])
        battle = _battle()
        battle.pending_spells.append(
            (battle.time_ms, 0, "SkeletonKingGraveyard", 9000, 14500))
        for _ in range(7):
            battle.step()
        children = [u for u in battle.units if u.card == "SkeletonKingSkeleton"]
        self.assertEqual(len(children), 1)
        child = children[0]
        self.assertTrue(child.is_clone)
        self.assertTrue(child.entity.clone)
        self.assertEqual((child.hp.hit_points, child.hp.maximum), (1, 1))
        self.assertEqual(child.hp.shield, 0)

    def test_ignore_clone_rows_are_passed_by_the_clone(self):
        # IgnoreClone marks a unit a Clone passes by (GoblinDrillDig,
        # Recruit_Chess). The clone filter reads the column and skips it while
        # still cloning an ordinary body in the same circle.
        self.assertEqual({k for k, v in CARDS.items() if v.get("ignore_clone")},
                         {"GoblinDrillDig", "Recruit_Chess"})
        battle = _battle()
        recruit = _place(battle, "Recruit_Chess", 9000, 14500)
        knight = _place(battle, "Knight", 9000, 14600)
        battle._clone_zone(0, 9000, 14500, SPELLS["Clone"], 11, "Epic")
        clones = [u for u in battle.units if u.is_clone]
        self.assertEqual([c.card for c in clones], ["Knight"])
        self.assertEqual((clones[0].entity.x, clones[0].entity.y),
                         (knight.entity.x, knight.entity.y))
        self.assertFalse(recruit.is_clone)
        self.assertFalse(recruit.entity.clone)

    def test_rows_that_need_a_clone_model(self):
        # The columns this engine would have to read to finish the model.
        self.assertEqual({k for k, v in SPELLS.items() if v.get("spawn_clones")},
                         {"SkeletonKingGraveyard"})
        self.assertEqual(CARDS["SkeletonKingSkeleton"]["custom_clone_filter"],
                         "filter_skeleton_king_skeletons")
        self.assertEqual({k for k, v in SPELLS.items()
                          if (v.get("buff_data") or {}).get("not_cloned")}, set())
        self.assertEqual({k for k, v in CARDS.items() if v.get("spawn_attach")},
                         {"IceWizardHero", "GoblinGiant", "Ram"})


class DeathOrderingTest(unittest.TestCase):
    def test_a_bomb_with_a_death_spawn_blasts_first_and_makes_its_recruit_after(self):
        # RoyalDelivery is the bomb row with both DeathDamage 150/3000 and a
        # death-spawned Recruit at radius 0. EntityDeaths does blast then spawn;
        # this engine queues the child for the next tick, so the blast cannot
        # reach it and the Recruit arrives at full 547.
        bomb = _token(_battle(), "RoyalDelivery")
        battle = bomb.battle
        victim = _place(battle, "Skeleton", 9000, 15000, side=1)
        self.assertEqual(victim.hp.hit_points, 81)
        battle.step()
        self.assertTrue(bomb.dead)
        self.assertTrue(victim.dead)
        queued = [(p[2], p[3], p[4], p[7],
                   p[8] if len(p) > 8 else None) for p in battle.pending_spawns]
        self.assertEqual(queued, [("Recruit", 9000, 14500, 0, None)])
        battle.step()
        recruits = [u for u in battle.units if u.card == "Recruit"]
        self.assertEqual(len(recruits), 1)
        self.assertEqual(recruits[0].hp.hit_points, 547)

    def test_a_container_blasts_for_163_then_makes_seven_deploying_skeletons(self):
        battle = _battle()
        container = _token(battle, "SkeletonContainer")
        # A Knight victim: the level-11 blast (163) would kill a Skeleton.
        victim = _place(battle, "Knight", 9000, 15200, side=1)
        battle.step()
        self.assertTrue(container.dead)
        # 1766 - 163: AEO.SkeletonBalloonExplosion 64 (shipped table, 2026-12;
        # real game > crforge) at level 11 since data-shipped (2026-12-01; wiki
        # 163). Was a Skeleton victim at 81 - 64 = 17 (raw), 81 - 52 on 2023.
        self.assertEqual(victim.hp.hit_points, 1766 - 163)
        queued = [(p[2], p[3], p[4], p[7]) for p in battle.pending_spawns]
        self.assertEqual(queued, [("Skeleton", x, y, 500)
                                  for x, y in _ring(POINT, 7, 1480)])
        battle.step()
        skeletons = [u for u in battle.units if u.card == "Skeleton"
                     and u is not victim]
        self.assertEqual(len(skeletons), 7)
        self.assertEqual([u.hp.hit_points for u in skeletons], [81] * 7)
        self.assertEqual([u.entity.state for u in skeletons], [4] * 7)  # DEPLOYING
        self.assertEqual([u.deploy_countdown for u in skeletons], [450] * 7)

    def test_balloon_to_container_to_skeletons_is_bounded(self):
        # SkeletonBalloon -> SkeletonContainerNew (deploy 600) -> seven
        # Skeletons. The chain leaves no pending work and no second generation.
        battle = _battle()
        balloon = _place(battle, "SkeletonBalloon", side=0)
        _kill(balloon)
        battle.step()
        queued = [(p[2], p[7]) for p in battle.pending_spawns]
        self.assertEqual(queued, [("SkeletonContainerNew", 600)])

        ticks = 0
        counts = {}
        while ticks < 20:
            battle.step()
            ticks += 1
            counts = _counts(battle)
            if counts.get("Skeleton") == 7:
                break
        self.assertEqual(counts.get("Skeleton"), 7)
        self.assertLessEqual(ticks, 16)
        self.assertEqual(battle.pending_spawns, [])
        self.assertNotIn("SkeletonContainer", counts)
        self.assertNotIn("SkeletonContainerNew", counts)

    def test_a_death_spawn_that_dies_on_its_creation_tick_terminates(self):
        # The shipped chain makes the container deploy for 600 ms. Forcing that
        # one queued deploy to 0 models the requested "unit whose death spawns
        # a unit that dies on the same tick": the container is created and dies
        # in the same cleanup, and its blast kills a 1-HP LavaHound, whose six
        # pups arrive on the next tick. Nothing loops.
        battle = _battle()
        hound = _place(battle, "LavaHound", 9000, 14400, side=1)
        hound.hp.hit_points = 1
        hound.speed_config.speed = 0
        balloon = _place(battle, "SkeletonBalloon", side=0, speed=0)
        _kill(balloon)
        battle.step()  # the Balloon dies and queues its container
        self.assertEqual([p[2] for p in battle.pending_spawns],
                         ["SkeletonContainerNew"])
        # Force the container's deploy time to zero, keeping its fly_from slot.
        battle.pending_spawns = [
            p[:7] + (0,) + tuple(p[8:]) for p in battle.pending_spawns]

        for _ in range(3):
            battle.step()
            counts = _counts(battle)
            self.assertLessEqual(counts.get("Skeleton", 0), 7)
            self.assertLessEqual(counts.get("LavaPups", 0), 6)
        self.assertEqual(_counts(battle), {"Skeleton": 7, "LavaPups": 6})
        # Five more ticks create nothing else: the chain has ended.
        for _ in range(5):
            battle.step()
        self.assertEqual(_counts(battle), {"Skeleton": 7, "LavaPups": 6})
        self.assertEqual(battle.pending_spawns, [])

    def test_the_royal_delivery_card_makes_its_impact_recruit_not_the_bomb_body(self):
        # The card path launches RoyalDeliveryProjectile and never spawns the
        # RoyalDelivery bomb row, so the row's blast and Recruit stay
        # unreachable through play_card. The projectile's own impact child is
        # read: one DeliveryRecruit at the played tile (a tile centre: play_card
        # places through deploy_mask, which moved the old (9000, 14500) aim to
        # (9500, 14500)), 547 HP and the
        # projectile row's 250 ms deploy.
        battle = _battle("RoyalDelivery")
        self.assertTrue(battle.play_card(0, "RoyalDelivery", 9500, 14500))
        # Royal Delivery waits its 3 s deploy (wiki Deploy Time 3 sec) before it lands (61 steps, was 4).
        for _ in range(61):
            battle.step()
        self.assertEqual([p for p in battle.projectiles], [])
        cards = {u.card for u in battle.units}
        self.assertNotIn("RoyalDelivery", cards)
        self.assertNotIn("Recruit", cards)
        recruits = [u for u in battle.units if u.card == "DeliveryRecruit"]
        self.assertEqual(len(recruits), 1)
        recruit = recruits[0]
        self.assertEqual((recruit.entity.x, recruit.entity.y), (9500, 14500))
        self.assertEqual(recruit.hp.hit_points, 547)
        # 250 ms in the projectile row, less the 50 ms tick the step already ran.
        self.assertEqual(recruit.deploy_countdown, 200)
        self.assertEqual(recruit.entity.state, 4)  # DEPLOYING
        self.assertFalse(getattr(recruit, "spawn_immune", False))


class ShieldAndInvisibleAtDeathTest(unittest.TestCase):
    def test_a_shield_absorbs_damage_before_hit_points(self):
        hit_points = HitPoints(100)
        hit_points.shield = 50
        hit_points.shield_maximum = 50
        first = DamageApplication.damage(hit_points, 30, 0, 0, 0, STANDARD_DAMAGE_QUERIES)
        self.assertEqual((first.applied, hit_points.hit_points, hit_points.shield,
                          first.died), (30, 100, 20, False))
        second = DamageApplication.damage(hit_points, 30, 0, 0, 0, STANDARD_DAMAGE_QUERIES)
        self.assertEqual((second.applied, hit_points.hit_points, hit_points.shield,
                          second.died), (20, 100, 0, False))
        third = DamageApplication.damage(hit_points, 30, 0, 0, 0, STANDARD_DAMAGE_QUERIES)
        self.assertEqual((third.applied, hit_points.hit_points, third.died),
                         (30, 70, False))
        last = DamageApplication.damage(hit_points, 100, 0, 0, 0, STANDARD_DAMAGE_QUERIES)
        self.assertEqual((last.died, hit_points.hit_points), (True, 0))
        self.assertFalse(hit_points.alive())

    def test_death_is_the_zero_hit_point_test_not_zero_shield(self):
        # A unit taken to 0 HP with 500 shield still dies and runs its death
        # spawn: the alive test reads hit points alone.
        battle = _battle()
        golem = _place(battle, "Golem", side=1)
        golem.hp.shield = 500
        golem.hp.shield_maximum = 500
        golem.hp.hit_points = 0
        self.assertFalse(golem.hp.alive())
        battle.step()
        self.assertTrue(golem.dead)
        self.assertEqual(golem.hp.shield, 500)
        self.assertEqual([p[2] for p in battle.pending_spawns],
                         ["Golemite", "Golemite"])

    def test_shipped_shield_rows_load_their_scaled_shield(self):
        # The rows publish ShieldHitpoints; Unit seeds the body's shield from
        # the column, scaled by the row's hit-points rule. At level 11 a Common
        # 94 base is 240 and 100 is 256. Re-pinned 2026-12 (real game >
        # crforge): Dark Prince and Guards read the shipped ShieldHitpoints
        # (94 / 100; the 2023 rows had 150 -> 384).
        expected = {"DarkPrince": (94, 240), "Recruit": (94, 240),
                    "SkeletonWarrior": (100, 256)}
        battle = _battle()
        for name, (base, scaled) in expected.items():
            self.assertEqual(CARDS[name]["shield_hitpoints"], base)
            unit = _place(battle, name, 9000, 14500)
            self.assertEqual((unit.hp.shield, unit.hp.shield_maximum),
                             (scaled, scaled))

    def test_invisibility_is_not_modelled_and_does_not_change_death(self):
        # InvisibilityArea publishes buff_data.invisible; the battle never reads
        # it, leaves no zone and no buff, and a unit still dies at 0 HP and runs
        # its death spawn. crforge's accepts() would refuse a character that is
        # not allowed to hit an invisible unit.
        self.assertTrue(SPELLS["InvisibilityArea"]["buff_data"]["invisible"])
        self.assertFalse(CARDS["Knight"].get("allow_area_dmg_when_invisible"))
        battle = _battle()
        golem = _place(battle, "Golem", side=1)
        battle.pending_spells.append(
            (battle.time_ms, 0, "InvisibilityArea", *POINT))
        battle.step()
        self.assertEqual(battle.zones, [])
        self.assertEqual(golem.status_buffs, {})
        self.assertFalse(hasattr(golem, "invisible"))
        golem.hp.hit_points = 0
        battle.step()
        self.assertTrue(golem.dead)
        self.assertEqual([p[2] for p in battle.pending_spawns],
                         ["Golemite", "Golemite"])


if __name__ == "__main__":
    unittest.main()
