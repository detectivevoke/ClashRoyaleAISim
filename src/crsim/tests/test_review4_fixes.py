# Review 4 fixes, each pinned by a test that failed before
# its fix:
#
#   R4-1  Clone keeps riders on their host: crforge CharacterSpawns.makeClone
#         (core/src/main/java/org/crforge/core/battle/unit/CharacterSpawns.java:
#         1712-1719 @ 1f4243c4) clones each rider in order and attaches the
#         rider's clone to the host's clone on the rider's angle.
#   R4-6  A clone's hero form is the original's, not inferred from card != row.
#   R4-7  hero_abilities registers no row hero_abilities_more owns, so the
#         effect a hero plays never depends on which module registered last.
#   R4-9  The rows an evolution module derives at run time are its battle's
#         overlay: another battle never sees them in the shared tables.

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import abilities, hero_abilities, hero_abilities_more, riders
from crsim.battle import Battle, Unit
from crsim import evolution
from crsim.card_data_all import CARDS as ALL_CARDS
from crsim.card_data_all import PROJECTILES as ALL_PROJECTILES
from crsim.card_data_all import SPELLS
from crsim.evolutions import elite_barbarians, goblin_barrel, lumberjack, royal_ghost

LEVEL = 11


def _battle(card):
    battle = Battle(decks=((card, "Clone") + ("Knight",) * 6, ("Knight",) * 8),
                    levels=(LEVEL, LEVEL))
    battle.sides[0].elixir = 100000
    return battle


def _play_and_clone(card):
    battle = _battle(card)
    battle.play_card(0, card, 9000, 8000)
    for _ in range(40):
        battle.step()
    host = next(u for u in battle.units if u.card == card and not u.dead
                and riders.rider_spec(u.row) is not None)
    battle._clone_zone(0, host.entity.x, host.entity.y, SPELLS["Clone"], LEVEL, "Epic")
    return battle, host


class CloneRidersTest(unittest.TestCase):
    def _check(self, card, rider_rows):
        battle, host = _play_and_clone(card)
        clones = [u for u in battle.units if u.is_clone]
        clone_host = [u for u in clones if u.row == host.row]
        self.assertEqual(len(clone_host), 1)
        clone_host = clone_host[0]
        rider_clones = [u for u in clones if u is not clone_host]
        self.assertEqual(sorted(u.row for u in rider_clones), sorted(rider_rows))
        self.assertEqual([r.rider_share for r in host.riders],
                         [r.rider_share for r in clone_host.riders])
        self.assertEqual(clone_host.riders, rider_clones)
        for rider in rider_clones:
            self.assertTrue(riders.is_attached(rider))
            self.assertIs(rider.rider_parent, clone_host)
            self.assertFalse(rider.hero_form)
            self.assertEqual(rider.ability_charges, 0)
            self.assertEqual(rider.hp.hit_points, 1)
        for _ in range(80):
            battle.step()
        for rider in rider_clones:
            if rider.dead or clone_host.dead:
                continue
            # An attached rider sits on its host's spawn-radius ring.
            self.assertLess(abs(rider.entity.y - clone_host.entity.y), 1500)
            self.assertLess(abs(rider.entity.x - clone_host.entity.x), 1500)

    def test_goblin_giant_clone_carries_its_spear_goblins(self):
        self._check("GoblinGiant", ["SpearGoblinGiant", "SpearGoblinGiant"])

    def test_ram_rider_clone_carries_its_rider(self):
        self._check("RamRider", ["RamRider"])


class CloneHeroFormTest(unittest.TestCase):
    def test_a_cloned_ram_is_not_a_hero_form(self):
        battle, host = _play_and_clone("RamRider")
        self.assertFalse(host.hero_form)
        clone = next(u for u in battle.units if u.is_clone and u.row == host.row)
        self.assertFalse(clone.hero_form)
        self.assertEqual(clone.ability_charges, 0)

    def test_a_body_whose_card_is_not_its_row_is_not_a_hero_form(self):
        battle = _battle("SkeletonArmy")
        unit = Unit(battle, battle._new_id(), 0, "troop", 9000, 8000, "SkeletonArmy",
                    level=LEVEL, row_override="Skeleton")
        self.assertFalse(unit.hero_form)
        self.assertEqual(unit.ability_charges, 0)

    def test_a_hero_row_is_still_a_hero_form(self):
        battle = _battle("Knight")
        unit = Unit(battle, battle._new_id(), 0, "troop", 9000, 8000, "Knight",
                    level=LEVEL, row_override="KnightHero")
        self.assertTrue(unit.hero_form)
        self.assertEqual(unit.ability_charges, 1)


class HeroRegistrationTest(unittest.TestCase):
    def test_hero_abilities_registers_no_row_of_hero_abilities_more(self):
        # Re-running hero_abilities' registration, as a reload or a later import
        # would, must not put a placeholder over a built effect.
        registered = []
        with mock.patch.object(abilities, "register",
                               lambda row, *_a, **_k: registered.append(row)),                 mock.patch.object(abilities, "on_new_unit", lambda fn: fn),                 mock.patch.object(abilities, "after_units", lambda fn: fn):
            hero_abilities.register_with_system()
        self.assertTrue(registered)
        self.assertEqual(sorted(set(registered) & set(hero_abilities_more.ABILITIES)), [])


def _tables():
    return set(ALL_CARDS), set(ALL_PROJECTILES)


class EvolutionRowOverlayTest(unittest.TestCase):
    def setUp(self):
        evolution.remove_runtime_rows()
        self.addCleanup(evolution.remove_runtime_rows)

    def _evolved_battle(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(LEVEL, LEVEL))
        battle.evolution.activate()
        lumberjack.ensure_rows()
        elite_barbarians.ensure_rows()
        goblin_barrel.install_rows()
        royal_ghost.ensure_summon_rows()
        unit = Unit(battle, battle._new_id(), 0, "troop", 9000, 8000, "RageBarbarian",
                    level=LEVEL, row_override=lumberjack.EVOLVED_ROW, deploy_ms=0)
        battle._register(unit)
        battle.step()
        return battle, unit

    def test_another_battle_never_sees_an_evolutions_rows(self):
        generated = _tables()
        battle, unit = self._evolved_battle()
        added = (_tables()[0] - generated[0], _tables()[1] - generated[1])
        self.assertIn(lumberjack.EVOLVED_ROW, added[0])
        # The Elite Barbarians' spear is a generated row since data-shipped
        # (2026-12-02: the generator emits the shipped EV1 projectile rows), so
        # ensure_rows adds nothing for it and it is in the generated tables.
        self.assertIn(elite_barbarians.SPEAR, generated[1])
        self.assertNotIn(elite_barbarians.SPEAR, added[1])
        # A plain battle made and run after it sees the generated tables only,
        # as an RL worker's next episode must.
        other = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(LEVEL, LEVEL))
        self.assertEqual(_tables(), generated)
        other.step()
        self.assertEqual(_tables(), generated)
        # The first battle keeps its rows: they come back when it runs again.
        battle.step()
        self.assertEqual(_tables(), (generated[0] | added[0], generated[1] | added[1]))
        self.assertFalse(unit.dead)
        other.play_card(0, "Knight", 9000, 8000)
        self.assertEqual(_tables(), generated)

    def test_a_fork_carries_its_sources_rows(self):
        from crsim import bridge as B
        generated = _tables()
        source = B.Bridge(decks=(("Knight",) * 8, ("Knight",) * 8))
        source.battle.evolution.activate()
        lumberjack.ensure_rows()
        source.step(1)
        with_rows = _tables()
        self.assertNotEqual(with_rows, generated)
        fork = source.fork()
        Battle(decks=(("Knight",) * 8, ("Knight",) * 8)).step()
        self.assertEqual(_tables(), generated)
        fork.step(1)
        self.assertEqual(_tables(), with_rows)


if __name__ == "__main__":
    unittest.main()
