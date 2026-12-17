# The five Clone corrections measured in test_clone_breadth.py, pinned after the
# port. Each test measures one rule against the shipped 16.635.8 rows at level
# 11 and the crforge source read at commit
# 1f4243c4aec474199ba83edc329b651686c350c6:
#
#   1  cloneSpawn      a cloned spawner's children are clones of 1 hit point
#                      (core/src/main/java/org/crforge/core/battle/unit/
#                       CharacterSpawns.java:1738-1748). A cloned Witch's four
#                      Skeletons are 1 HP and carry both clone marks.
#   2  makeClone       a champion's clone keeps the champion row and ability
#                      (CharacterEntity.java:1104-1107,1662-1722): the cloned
#                      KnightHero keeps KnightHero, hero_form and its 1 charge.
#   3  markClone       the unit flag and the view flag are set together
#                      (CharacterEntity.java:1117-1149): entity.clone is true.
#   4  mayBeCloned     IgnoreClone is honoured (CharacterEntity.java:1204-1213;
#                      AreaEffectEntity.onHitFilter, AreaEffectEntity.java:
#                      1155-1174): GoblinDrillDig and Recruit_Chess are passed.
#   5  areaSpawn       SpawnClones makes every child a clone of 1 hit point
#                      (CharacterSpawns.java:1386-1431): SkeletonKingGraveyard's
#                      SkeletonKingSkeleton arrives at 1 HP and clone-flagged.
#
# Ported from crforge (https://github.com/voonhous/crforge) @ 1f4243c4.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import state as S
from crsim.battle import Battle, Unit
from crsim.card_data_all import CARDS, SPELLS

LEVEL = 11
POINT = (9000, 14500)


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
    """Register a level-11 body directly, optionally standing still."""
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


def _advance(battle, ticks):
    for _ in range(ticks):
        battle.step()


class CloneSpawnerChildTest(unittest.TestCase):
    def test_a_cloned_witch_spawns_four_one_hp_clone_skeletons(self):
        data = CARDS["Witch"]
        self.assertEqual((data["spawn_character"], data["spawn_number"],
                          data["spawn_interval"]), ("Skeleton", 4, 0))
        battle = _battle()
        witch = _place(battle, "Witch", 9000, 10000, still=False)
        battle.pending_spells.append((battle.time_ms, 0, "Clone", 9000, 10000))
        battle.step()
        clone = _clones(battle)[0]
        self.assertEqual((clone.card, clone.hp.hit_points), ("Witch", 1))

        # Kill the original so every Skeleton measured below is the clone's.
        witch.hp.hit_points = 0
        battle.step()
        self.assertTrue(witch.dead)

        _advance(battle, 150)
        skeletons = [u for u in battle.units if u.card == "Skeleton"]
        self.assertEqual(len(skeletons), 4)
        self.assertEqual([u.hp.hit_points for u in skeletons], [1] * 4)
        self.assertEqual([u.hp.maximum for u in skeletons], [1] * 4)
        self.assertEqual([u.is_clone for u in skeletons], [True] * 4)
        self.assertEqual([u.entity.clone for u in skeletons], [True] * 4)
        self.assertEqual([u.hp.shield for u in skeletons], [0] * 4)
        self.assertEqual(clone.hp.hit_points, 1)
        self.assertFalse(clone.dead)


class CloneHeroRowTest(unittest.TestCase):
    def test_a_cloned_knight_hero_keeps_its_row_form_and_charge(self):
        battle = _battle()
        hero = _place(battle, "KnightHero", *POINT, row_override="KnightHero")
        self.assertEqual((hero.row, hero.hero_form, hero.ability_charges),
                         ("KnightHero", True, 1))
        battle.pending_spells.append((battle.time_ms, 0, "Clone", *POINT))
        battle.step()
        clone = _clones(battle)[0]
        self.assertEqual(clone.card, "KnightHero")
        self.assertEqual(clone.row, "KnightHero")
        self.assertTrue(clone.hero_form)
        # Re-pinned (was 1): the ability system gives a clone no charge
        # (crforge AbilityCommand CLONE gate; abilities.AbilitySystem.on_new_unit).
        self.assertEqual(clone.ability_charges, 0)
        self.assertEqual((clone.cast_until_ms, clone.ability_until_ms), (0, 0))
        self.assertEqual((clone.hp.hit_points, clone.hp.maximum), (1, 1))
        self.assertEqual(clone.level, LEVEL)


class CloneViewFlagTest(unittest.TestCase):
    def test_the_clone_sets_both_the_unit_and_the_entity_view_flag(self):
        battle = _battle()
        _place(battle, "Knight", *POINT)
        battle._clone_zone(0, POINT[0], POINT[1], SPELLS["Clone"], LEVEL, "Epic")
        clone = _clones(battle)[0]
        self.assertTrue(clone.is_clone)
        self.assertTrue(clone.entity.clone)
        self.assertFalse([u for u in battle.units
                          if not u.is_clone and u.entity.clone])


class IgnoreCloneTest(unittest.TestCase):
    def test_ignore_clone_rows_are_passed_by_the_clone(self):
        self.assertEqual({k for k, v in CARDS.items() if v.get("ignore_clone")},
                         {"GoblinDrillDig", "Recruit_Chess"})
        battle = _battle()
        # Both are placed as troops so the kind filter cannot be the reason
        # they are passed: the IgnoreClone column alone refuses them.
        dig = _place(battle, "GoblinDrillDig", 8900, 14500)
        recruit = _place(battle, "Recruit_Chess", 9100, 14500)
        knight = _place(battle, "Knight", 9000, 14500)
        battle._clone_zone(0, POINT[0], POINT[1], SPELLS["Clone"], LEVEL, "Epic")
        clones = _clones(battle)
        self.assertEqual([c.card for c in clones], ["Knight"])
        self.assertEqual((clones[0].entity.x, clones[0].entity.y),
                         (knight.entity.x, knight.entity.y))
        self.assertFalse(dig.is_clone)
        self.assertFalse(recruit.is_clone)
        self.assertFalse(dig.entity.clone)
        self.assertFalse(recruit.entity.clone)


class SpawnClonesAreaTest(unittest.TestCase):
    def test_skeleton_king_graveyard_children_are_one_hp_clones(self):
        self.assertTrue(SPELLS["SkeletonKingGraveyard"]["spawn_clones"])
        battle = _battle()
        battle.pending_spells.append(
            (battle.time_ms, 0, "SkeletonKingGraveyard", *POINT))
        _advance(battle, 7)
        children = [u for u in battle.units if u.card == "SkeletonKingSkeleton"]
        self.assertEqual(len(children), 1)
        child = children[0]
        self.assertEqual((child.hp.hit_points, child.hp.maximum), (1, 1))
        self.assertTrue(child.is_clone)
        self.assertTrue(child.entity.clone)
        self.assertEqual(child.hp.shield, 0)


class EvolvedCloneTest(unittest.TestCase):
    """Cloning an evolved body used to raise KeyError (its row is not in the generated
    tables); found by tools/pro_replay_check.py in recorded games."""

    def test_every_evolved_troop_can_be_cloned(self):
        from crsim import evolution
        evolution._ensure_builtin()
        cloned = 0
        for row in sorted(evolution._SUMMONED_ROWS):
            with self.subTest(row=row):
                battle = _battle()
                unit = battle.evolution.spawn_unit(0, row, *POINT, level=LEVEL, deploy_ms=0)
                if unit.kind != "troop":
                    continue
                battle._clone_zone(0, POINT[0], POINT[1], SPELLS["Clone"], LEVEL, "Common")
                clones = [u for u in battle.units if u.is_clone]
                if not clones:
                    continue
                cloned += 1
                # The evolved rows name the plain body as their ClonedVersion; a name the
                # tables do not carry (Ghost_EV1_Clone) copies the evolved body.
                named = evolution.evolved_row(row).get("cloned_version")
                named = named if named in CARDS else None
                self.assertEqual(clones[0].row, named or row)
                self.assertEqual(clones[0].evolved, not named)
                self.assertEqual(clones[0].hp.hit_points, 1)
                self.assertEqual(clones[0].card, unit.card)
                for _ in range(40):
                    battle.step()
        self.assertGreater(cloned, 30)


if __name__ == "__main__":
    unittest.main()
