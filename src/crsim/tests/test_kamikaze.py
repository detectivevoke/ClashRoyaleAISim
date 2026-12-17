# The rows that publish Kamikaze, and what the shipped reference does with them.
#
# Reference row data: crforge tables 16.635.8 characters.json (the same rows the
# generator reads into card_data_all.CARDS) @
# 1f4243c4aec474199ba83edc329b651686c350c6.
#
# Reference code:
#   * CharacterEntity.hitEnded (core/.../battle/unit/CharacterEntity.java:3786)
#     runs at the end of every hit: a row with Kamikaze destroys itself with its
#     whole hit points after the direct hit or launch; a row with a non-zero
#     KamikazeTime only marks the hit ended and drains its hit points over that
#     time, with itself as the attacker, its hits still landing.
#   * HitApplication.apply (core/.../pathfinding/target/HitApplication.java:215)
#     skips that end for a hit discarded for distance when the published global
#     LOGIC_SKIP_KAMIKAZE_ON_DISCARDED_HIT is set, which it is in 16.635.8
#     globals.json.
#   * HitQueue.kamikazeKill queues the one self-kill; EntityDeaths runs the death
#     slot once, so BattleRam (DeathSpawnCharacter Barbarian, count 2) leaves two
#     Barbarians.
#
# Every row a shipped card reaches with Kamikaze:
#   BattleRam       KamikazeTime 0    dies on its hit, spawns 2 Barbarians
#   ElectroSpirit   KamikazeTime 0    dies on its projectile launch
#   FireSpirits     KamikazeTime 0    dies on its projectile launch
#   HealSpirit      KamikazeTime 0    dies on its projectile launch
#   IceSpirits      KamikazeTime 0    dies on its projectile launch
#   SkeletonBalloon KamikazeTime 500  lives, drains all HP over 500 ms, then
#                                     spawns SkeletonContainerNew
#   Wallbreaker     KamikazeTime 0    dies on its projectile launch
# Balloon publishes no Kamikaze column and is not in this list.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, TICK_MS
from crsim.card_data_all import CARDS

OWN_START = (3500, 22000)
KAMIKAZE_ROWS = {
    "BattleRam", "ElectroSpirit", "FireSpirits", "HealSpirit", "IceSpirits",
    "SkeletonBalloon", "Wallbreaker",
    # Added 2026-12-01 (building-mech-2): the Suspicious Bush row now carries
    # its toml's Kamikaze = true (suspicious_bush.toml); real game: it breaks
    # into two Bush Goblins when it reaches a building.
    "SuspiciousBush",
    # Added 2026-12-02 (data-shipped): the generator reads the table's Kamikaze
    # column, so the evolved Wall Breaker's mini runners and the Goblin
    # Demolisher's kamikaze form carry their shipped Kamikaze = true.
    "Wallbreaker_mini", "GoblinDemolisher_kamikaze_form",
}


def _tower(battle, side):
    return next(u for u in battle.units if u.side == side and u.slot == "left")


def _spawn(battle, side, card, x, y):
    battle._spawn(side, card, x, y, deploy_ms=0)
    return [u for u in battle.units if u.card == card and u.side == side][-1]


def _pending_children(battle, child):
    return [entry for entry in battle.pending_spawns if entry[2] == child]


def _barbarians(battle):
    return [u for u in battle.units
            if u.side == 0 and u.card == "Barbarian" and u.kind == "troop"]


class PublishedRowsTest(unittest.TestCase):
    """The playable rows and their reference columns."""

    def test_the_playable_kamikaze_rows(self):
        self.assertEqual({name for name, row in CARDS.items() if row.get("kamikaze")},
                         KAMIKAZE_ROWS)

    def test_balloon_is_not_kamikaze(self):
        self.assertFalse(CARDS["Balloon"].get("kamikaze"))
        self.assertNotIn("Balloon", KAMIKAZE_ROWS)

    def test_only_skeleton_balloon_has_a_kamikaze_time(self):
        timed = {name for name in KAMIKAZE_ROWS
                 if (CARDS[name].get("kamikaze_time") or 0) > 0}
        self.assertEqual(timed, {"SkeletonBalloon"})
        self.assertEqual(CARDS["SkeletonBalloon"]["kamikaze_time"], 500)
        self.assertEqual(CARDS["BattleRam"]["death_spawn_character"], "Barbarian")
        self.assertEqual(CARDS["BattleRam"]["death_spawn_count"], 2)


class BattleRamTest(unittest.TestCase):
    """The ram deals its hit, then runs its one death slot."""

    def test_it_lands_its_hit_then_spawns_two_barbarians_exactly_once(self):
        battle = Battle(decks=(("BattleRam",) * 8, ("Knight",) * 8))
        tower = _tower(battle, 1)
        unit = _spawn(battle, 0, "BattleRam", *OWN_START)
        previous = tower.hp.hit_points
        drop = 0
        for _ in range(120):
            battle.step()
            drop = previous - tower.hp.hit_points
            if drop > 5:
                break
            previous = tower.hp.hit_points
        self.assertGreater(drop, 0)
        self.assertEqual(drop, unit.damage)
        self.assertTrue(unit.dead)
        self.assertEqual(len(_pending_children(battle, "Barbarian")), 2)
        # A second death pass (the tick's cleanup, or a stray caller) must not
        # spawn the row's children again.
        battle.on_death(unit)
        unit.hit_queries.hit_ended()
        self.assertEqual(len(_pending_children(battle, "Barbarian")), 2)
        for _ in range(30):
            battle.step()
        self.assertEqual(len(_barbarians(battle)), 2)
        for _ in range(20):
            battle.step()
        self.assertEqual(len(_barbarians(battle)), 2)

    def test_a_bare_hit_end_with_no_hit_behind_it_does_not_kill(self):
        battle = Battle(decks=(("BattleRam",) * 8, ("Knight",) * 8))
        unit = _spawn(battle, 0, "BattleRam", *OWN_START)
        self.assertFalse(unit.target.hit_started)
        unit.hit_queries.hit_ended()
        self.assertFalse(unit.dead)
        self.assertEqual(_pending_children(battle, "Barbarian"), [])

    def test_it_does_not_die_to_a_hit_discarded_for_distance(self):
        battle = Battle(decks=(("BattleRam",) * 8, ("Knight",) * 8))
        tower = _tower(battle, 1)
        # Far outside its attack range, so the hit is discarded for distance
        # and deals nothing; LOGIC_SKIP_KAMIKAZE_ON_DISCARDED_HIT keeps it alive.
        unit = _spawn(battle, 0, "BattleRam", 3500, 15000)
        previous = tower.hp.hit_points
        missed = unit._hit_sink(tower.view, -1, 0, True)
        self.assertTrue(missed)
        self.assertFalse(unit.dead)
        self.assertEqual(tower.hp.hit_points, previous)
        self.assertEqual(_pending_children(battle, "Barbarian"), [])

        # Another discarded hit changes nothing either.
        missed = unit._hit_sink(tower.view, -1, 0, True)
        self.assertTrue(missed)
        self.assertFalse(unit.dead)
        self.assertEqual(_pending_children(battle, "Barbarian"), [])

    def test_a_landed_hit_still_kills_it_after_a_discarded_one(self):
        battle = Battle(decks=(("BattleRam",) * 8, ("Knight",) * 8))
        tower = _tower(battle, 1)
        unit = _spawn(battle, 0, "BattleRam", 3500, 15000)
        self.assertTrue(unit._hit_sink(tower.view, -1, 0, True))
        self.assertFalse(unit.dead)
        # Put it in range and land the next hit: the flag is still armed.
        unit.entity.x, unit.entity.y = 3500, 24500
        missed = unit._hit_sink(tower.view, -1, 0, True)
        self.assertFalse(missed)
        self.assertTrue(unit.dead)
        self.assertEqual(len(_pending_children(battle, "Barbarian")), 2)
        # The death slot runs once even when several paths reach it.
        battle.on_death(unit)
        self.assertEqual(len(_pending_children(battle, "Barbarian")), 2)


class KamikazeTimeTest(unittest.TestCase):
    """SkeletonBalloon only starts a drain at its hit's end."""

    def test_hit_end_starts_the_500_ms_drain_instead_of_killing(self):
        battle = Battle(decks=(("SkeletonBalloon",) * 8, ("Knight",) * 8))
        own_tower = _tower(battle, 0)
        # Beside its own tower so nothing else damages it while it drains.
        unit = _spawn(battle, 0, "SkeletonBalloon", 3500, 8500)
        missed = unit._hit_sink(own_tower.view, -1, 0, True)
        self.assertFalse(missed)
        self.assertFalse(unit.dead)
        visits = max(1, CARDS["SkeletonBalloon"]["kamikaze_time"] // TICK_MS)
        share = max(1, unit.hp.maximum // visits)
        self.assertEqual(unit.decay_step, share * 100)
        self.assertEqual(unit.hp.decay_step, share * 100)
        ticks = 0
        for _ in range(30):
            if unit.dead:
                break
            battle.step()
            ticks += 1
        self.assertTrue(unit.dead)
        self.assertGreater(ticks, 1)
        self.assertEqual(len(_pending_children(battle, "SkeletonContainerNew")), 1)


if __name__ == "__main__":
    unittest.main()
