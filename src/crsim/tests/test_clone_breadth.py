# Breadth audit of the Clone card: what the cast reaches, what the clone body
# carries, what it does afterwards, and where the engine and crforge diverge.
#
# Method: put bodies on side 0's half with Battle._register (or _spawn for a
# tower-silent battle), set the body still, cast Clone through play_card (or
# Battle._clone_zone for the body-level measurements), and step 50 ms ticks.
# Every number is the shipped 16.635.8 row read from card_data_all.CARDS /
# SPELLS at level 11, and the level-11 Clone row (radius 3000).
#
#   #   question                      measured in this engine
#   --  ----------------------------  --------------------------------------
#   1   own troops in the circle      every own live non-clone troop whose
#                                     body overlaps the 3000 circle: ground
#                                     (Knight, Musketeer) and air (BabyDragon),
#                                     one clone each, at the original point.
#   2   own buildings in the circle   NOT cloned: the filter is
#                                     unit.kind == "troop", so Cannon and
#                                     Tombstone are passed over even though
#                                     crforge's query refuses a building for
#                                     its own reason (AreaEffectEntity:88-91).
#   3   enemy / outside              not cloned; the side test and the circle
#                                     test both refuse.
#   4   clone body                   1/1 HP, no shield, level 11, same side,
#                                     same card, same entity.x/y and tile,
#                                     state MOVING (1), deploy_countdown 0,
#                                     is_clone true, air flag copied. The
#                                     original keeps its HP and state. The
#                                     entity view's own clone flag is NOT set
#                                     (crforge sets both the unit and the view);
#                                     the state is MOVING rather than crforge's
#                                     CLONE_SETUP (8).
#   5   already a clone               skipped: _clone_zone tests unit.is_clone
#                                     before making anything. A second Clone
#                                     therefore reaches only the originals.
#   6   spawner clone                the clone spawns its own children, and as
#                                     crforge's cloneSpawn does they are clones
#                                     of 1 HP (re-pinned from full-HP bodies).
#   7   hero clone                   card/row, hero_form and the champion
#                                     ability charge are kept, as crforge
#                                     clones a champion from its own row
#                                     (re-pinned from a lost form).
#   8   duration / decay             no clone lifetime and no decay: a clone of
#                                     a 5000 ms row sets hp.decay_step 0 and
#                                     outlives its original. crforge also has no
#                                     clone lifetime; only the 500 ms move
#                                     apart, which this engine omits.
#   9   empty area                   no clone, no zone, no pending work; the
#                                     spell is still spent and cycles.
#
# Reference: crforge @ 1f4243c4aec474199ba83edc329b651686c350c6,
#   core/src/main/java/org/crforge/core/battle/unit/CharacterSpawns.java:1662-1722
#     (makeClone: same point, cloned row, spell level rebased to the row's
#      rarity, 1/1 HP, buffs copied, 500 ms move apart, rider clones),
#   core/src/main/java/org/crforge/core/battle/unit/CharacterEntity.java:1117-1149
#     (markClone: 1/1 HP, shield 1 for a shielded original, 0 otherwise),
#   CharacterEntity.java:1204-1257 (mayBeCloned: dead, attached, ignore_clone
#     and a clone reached by an action are refused),
#   CharacterEntity.java:1264 (cloneRow: the row's cloned version),
#   core/src/main/java/org/crforge/core/battle/unit/AreaEffectEntity.java:88-91
#     (a Clone's query: own side, alive, not hidden/untouchable, not a building,
#      not ignore_clone, not a clone),
#   CharacterSpawns.java:1738-1748 (cloneSpawn: a clone's child is a clone).
#
#   (https://github.com/voonhous/crforge)

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, Unit
from crsim.card_data_all import CARDS, SPELLS

LEVEL = 11
POINT = (9000, 14500)
OWN_HALF = (9000, 10000)


def _battle(card="Clone"):
    """A battle with every tower silent and `card` in hand slot 0."""
    battle = Battle(decks=((card,) + ("Knight",) * 7, ("Knight",) * 8),
                    levels=(LEVEL, LEVEL))
    battle.sides[0].elixir = 100000
    battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
    for unit in list(battle.units):
        unit.hold_fire = True
        unit.activation_delay_ms = 10 ** 9
        unit.target.targeting_component_active = False
    return battle


def _place(battle, card, x=POINT[0], y=POINT[1], side=0, kind="troop",
           row_override=None, still=True):
    """Register a body directly, at level 11, optionally standing still."""
    unit = Unit(battle, battle._new_id(), side, kind, x, y, card, level=LEVEL,
                row_override=row_override)
    battle._register(unit)
    unit.deploy_countdown = 0
    unit.target.targeting_component_active = False
    if still:
        unit.wait_countdown = 200000
        unit.entity.state = S.WAITING_TO_DEPLOY
    else:
        unit.wait_countdown = 0
        unit.entity.state = S.MOVING
    return unit


def _clones(battle):
    return [u for u in battle.units if u.is_clone]


def _cast(battle, x=POINT[0], y=POINT[1]):
    battle.pending_spells.append((battle.time_ms, 0, "Clone", x, y))


def _advance(battle, ticks):
    for _ in range(ticks):
        battle.step()


class CloneReachTest(unittest.TestCase):
    def test_the_cast_reaches_own_ground_and_air_troops_but_no_building(self):
        battle = _battle("Clone")
        knight = _place(battle, "Knight", 9000, 14500)
        musketeer = _place(battle, "Musketeer", 9500, 14500)
        dragon = _place(battle, "BabyDragon", 8800, 14700)
        cannon = _place(battle, "Cannon", 8700, 14200, kind="building")
        tombstone = _place(battle, "Tombstone", 9300, 14200, kind="building")
        enemy = _place(battle, "Knight", 9050, 14500, side=1)
        outside = _place(battle, "Knight", 9000, 18000)

        self.assertTrue(battle.play_card(0, "Clone", 9200, 14500))
        # Each clone is made on its original's point; in the same step the
        # ground clones, already attacking the adjacent enemy, are pushed off
        # the originals they overlap (push pass in every state, as crforge),
        # so the creation point is captured at registration.
        created = {}
        register = battle._register

        def capture(unit):
            if unit.is_clone:
                created[unit.id] = (unit.entity.x, unit.entity.y)
            return register(unit)
        battle._register = capture
        battle.step()
        del battle._register

        clones = _clones(battle)
        self.assertEqual([c.card for c in clones],
                         ["Knight", "Musketeer", "BabyDragon"])
        self.assertEqual([c.entity.air for c in clones], [False, False, True])
        self.assertEqual((knight.entity.air, dragon.entity.air), (False, True))
        self.assertFalse(cannon.is_clone)
        self.assertFalse(tombstone.is_clone)
        self.assertFalse(enemy.is_clone)
        self.assertFalse(outside.is_clone)
        self.assertEqual([created[c.id][0] for c in clones],
                         [knight.entity.x, musketeer.entity.x, dragon.entity.x])
        self.assertEqual([created[c.id][1] for c in clones],
                         [knight.entity.y, musketeer.entity.y, dragon.entity.y])
        self.assertEqual(battle.zones, [])
        self.assertEqual(len(_clones(battle)), 3)

    def test_the_circle_counts_the_body_radius_on_top_of_3000(self):
        battle = _battle()
        _place(battle, "Knight", POINT[0], POINT[1])
        inside = _place(battle, "Musketeer", POINT[0] + 3400, POINT[1])
        outside = _place(battle, "Archer", POINT[0] + 3600, POINT[1])
        _cast(battle, *POINT)
        battle.step()
        cloned = {c.card for c in _clones(battle)}
        self.assertEqual(cloned, {"Knight", "Musketeer"})
        self.assertFalse(outside.is_clone)
        self.assertEqual(inside.card, "Musketeer")
        self.assertGreater(3400, 3000)
        self.assertGreater(3600, 3000 + CARDS["Archer"]["collision_radius"])

    def test_empty_area_and_buildings_only_make_no_clone(self):
        battle = _battle("Clone")
        _place(battle, "Cannon", 9000, 14500, kind="building")
        _place(battle, "Tombstone", 9000, 15000, kind="building")
        _place(battle, "Knight", 9000, 25000, side=1)
        before = battle.sides[0].whole_elixir()
        self.assertTrue(battle.play_card(0, "Clone", 9000, 14500))
        battle.step()
        self.assertEqual(_clones(battle), [])
        self.assertEqual(battle.zones, [])
        self.assertEqual(battle.pending_spells, [])
        self.assertEqual(before - battle.sides[0].whole_elixir(),
                         battle._cost("Clone"))
        self.assertEqual(battle._cost("Clone"), 3)


class CloneBodyTest(unittest.TestCase):
    def test_the_clone_copies_the_point_tile_side_and_row_and_starts_moving(self):
        battle = _battle()
        knight = _place(battle, "Knight", *POINT)
        self.assertEqual(knight.entity.state, S.WAITING_TO_DEPLOY)
        battle._clone_zone(0, POINT[0], POINT[1], SPELLS["Clone"], LEVEL, "Common")
        clone = _clones(battle)[0]

        self.assertEqual(clone.card, "Knight")
        self.assertEqual(clone.kind, "troop")
        self.assertEqual(clone.side, 0)
        self.assertEqual((clone.entity.x, clone.entity.y), POINT)
        self.assertEqual((clone.entity.x // 500, clone.entity.y // 500), (18, 29))
        self.assertEqual((knight.entity.x // 500, knight.entity.y // 500), (18, 29))
        self.assertEqual((clone.hp.hit_points, clone.hp.maximum), (1, 1))
        self.assertEqual((clone.hp.team_pools[0], clone.hp.team_pools[1]), (1, 1))
        self.assertEqual((clone.hp.shield, clone.hp.shield_maximum), (0, 0))
        self.assertEqual(clone.level, LEVEL)
        self.assertTrue(clone.is_clone)
        # Re-pinned (was False): crforge CharacterEntity.markClone
        # (CharacterEntity.java:1131-1132 @ 1f4243c4) sets the unit flag and
        # the view flag together; test_clone_fixes.CloneViewFlagTest pins it.
        self.assertTrue(clone.entity.clone)
        self.assertEqual(clone.entity.state, S.MOVING)
        self.assertEqual(clone.deploy_countdown, 0)
        self.assertEqual((clone.hp.decay_step, clone.hp.decay_carry), (0, 0))
        # The original is untouched: full HP, still waiting, not marked.
        self.assertEqual(knight.hp.hit_points, 1766)
        self.assertEqual(knight.entity.state, S.WAITING_TO_DEPLOY)
        self.assertFalse(knight.is_clone)
        # On its first visit the clone walks; it is not held on the point
        # (crforge's CLONE_SETUP would hold it). Re-pinned 2026-12-01
        # (replay-reds) from (9000, 14410): the waiting original now faces
        # forward from creation (crforge createView), so the clone's first
        # step also steers off it.
        battle.step()
        self.assertEqual((clone.entity.x, clone.entity.y), (9056, 14368))
        self.assertEqual((knight.entity.x, knight.entity.y), POINT)

    def test_a_second_clone_never_reaches_the_first_clone(self):
        battle = _battle()
        knight = _place(battle, "Knight", *POINT)
        _cast(battle)
        battle.step()
        self.assertEqual(len(_clones(battle)), 1)

        # A second cast at the same point clones the one original again.
        _cast(battle)
        battle.step()
        self.assertEqual(len(_clones(battle)), 2)
        self.assertEqual([c.card for c in _clones(battle)], ["Knight", "Knight"])
        self.assertEqual(len({c.id for c in _clones(battle)}), 2)
        self.assertEqual(knight.id, [u for u in battle.units if not u.is_clone
                                    and u.kind == "troop"][0].id)

        # With only clones left (the original killed), the cast makes nothing.
        knight.hp.hit_points = 0
        knight.dead = True
        battle.step()
        self.assertTrue(knight.removed)
        clones_before = {c.id for c in _clones(battle)}
        self.assertEqual(len(clones_before), 2)
        _cast(battle)
        battle.step()
        self.assertEqual({c.id for c in _clones(battle)}, clones_before)


class CloneSpawnerTest(unittest.TestCase):
    def test_a_cloned_witch_spawns_one_hp_clone_skeletons(self):
        # Witch: spawn_number 4, spawn_pause_time 7000, one Skeleton per firing
        # in a wave (spawn_interval 0 means the whole wave of 4 at once, which
        # the cadence test pins at arrival tick 141 from the play tick).
        data = CARDS["Witch"]
        self.assertEqual((data["spawn_character"], data["spawn_number"],
                          data["spawn_pause_time"], data["spawn_interval"]),
                         ("Skeleton", 4, 7000, 0))
        battle = _battle()
        witch = _place(battle, "Witch", *OWN_HALF, still=False)
        _cast(battle, *OWN_HALF)
        battle.step()
        clone = _clones(battle)[0]
        self.assertEqual((clone.card, clone.hp.hit_points), ("Witch", 1))

        # Kill the original so every child measured below is the clone's.
        witch.hp.hit_points = 0
        battle.step()
        self.assertTrue(witch.dead)

        _advance(battle, 150)
        skeletons = [u for u in battle.units if u.card == "Skeleton"]
        self.assertEqual(len(skeletons), 4)
        # Re-pinned (was 81 HP, not clones): crforge CharacterSpawns.java:232
        # calls cloneSpawn on every periodic spawner child, and cloneSpawn
        # (CharacterSpawns.java:1738-1748 @ 1f4243c4) marks a clone's child a
        # clone of 1 hit point. Red until the battle.py spawner-child fix lands
        # (owned by another fixer); test_clone_fixes.CloneSpawnerChildTest.
        self.assertEqual([u.hp.hit_points for u in skeletons], [1] * 4)
        self.assertEqual([u.is_clone for u in skeletons], [True] * 4)
        self.assertEqual(clone.hp.hit_points, 1)
        self.assertFalse(clone.dead)


class CloneHeroTest(unittest.TestCase):
    def test_a_hero_clone_keeps_the_row_and_the_champion_form(self):
        battle = _battle()
        hero = _place(battle, "KnightHero", *POINT, row_override="KnightHero")
        self.assertTrue(hero.hero_form)
        self.assertEqual(hero.ability_charges, 1)
        _cast(battle)
        battle.step()
        clone = _clones(battle)[0]
        self.assertEqual(clone.card, "KnightHero")
        self.assertEqual(clone.row, "KnightHero")
        self.assertEqual((clone.hp.hit_points, clone.level), (1, LEVEL))
        # Re-pinned (was hero_form False, 0 charges): crforge makeClone builds
        # the clone from original.cloneRow() (CharacterEntity.java:1265-1268,
        # CharacterSpawns.java:1662-1679 @ 1f4243c4), the champion's own row,
        # so the clone keeps the hero form and its charge; test_clone_fixes.
        # CloneHeroRowTest pins the same.
        self.assertTrue(clone.hero_form)
        # Re-pinned (was 1): the ability system gives a clone no charge
        # (crforge AbilityCommand CLONE gate; abilities.AbilitySystem.on_new_unit).
        self.assertEqual(clone.ability_charges, 0)
        self.assertEqual((clone.cast_until_ms, clone.ability_until_ms), (0, 0))


class CloneLifetimeTest(unittest.TestCase):
    def test_a_clone_of_an_expiring_row_has_no_decay_and_outlives_it(self):
        row = CARDS["IceWizardHero_IceCube"]
        self.assertEqual((row["life_time"], row["hitpoints"]), (5000, 104))
        battle = _battle()
        cube = _place(battle, "IceWizardHero_IceCube", *POINT, still=False)
        self.assertGreater(cube.hp.decay_step, 0)
        _cast(battle)
        battle.step()
        clone = _clones(battle)[0]
        self.assertEqual((clone.hp.hit_points, clone.hp.maximum), (1, 1))
        self.assertEqual((clone.hp.decay_step, clone.hp.decay_carry), (0, 0))

        _advance(battle, 120)  # 6 s: past the row's 5000 ms lifetime
        self.assertTrue(cube.dead)
        self.assertFalse(clone.dead)
        self.assertEqual(clone.hp.hit_points, 1)
        self.assertFalse(clone.removed)
        # No clone lifetime exists in crforge either; only the 500 ms move
        # apart, which this engine does not model (test_death_and_clone pins
        # the shared tile in the first tick).


if __name__ == "__main__":
    unittest.main()
