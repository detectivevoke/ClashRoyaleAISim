# Audit: shield seeding and the ignore-pushback gates, measured against crforge.
#
# Shield. crforge WorldEntity.java:357-360 @
# 1f4243c4aec474199ba83edc329b651686c350c6 starts a body's shield full at its
# row's ShieldHitpoints for the level by the card hit-points rule (shieldAt,
# :1566-1577); the row's maximum is both the shield and its maximum. Damage
# drains the shield first and the hit's excess past the shield is lost
# (DamageApplication.java; this port's combat._subtract). Death remains the
# hit-point test alone, so a body at 0 HP with shield left still dies.
#
# Pushback. crforge PushbackRequest.java:82-101 @
# 1f4243c4aec474199ba83edc329b651686c350c6 refuses a push when the row ignores
# it (UnitRecords.java:546 -> CharacterEntity.java:371-373), a buff refuses it
# (BuffRecords.java:247, CharacterEntity.java:376-378), or the entity carries
# NO_PUSHBACK. The rolling Log's row is PushbackAll, so its request lifts those
# gates (HitQueue.java:1320-1322, PushbackRequest.java:85-91): a Giant that
# ignores pushback still takes the Log's 700.
#
# Measured on this tree, 50 ms ticks, game units:
#
#   DarkPrince shield at level 1 / 11 / 16     150 / 384 / 613
#   hits of 100 to remove it                   2 / 4 / 7
#   HP while the shield remains                untouched (469/1200/1918 max)
#   first damage after the shield is gone      100 off HP
#
#   Fireball push, ordinary Knight              (0, +1000)
#   Fireball push, NO_PUSHBACK Knight           (0, 0)
#   Fireball push, buff ImmuneToWeakPushback    (0, 0)
#   Fireball push, Giant (row IgnorePushback)   (0, 0)
#   Log push, Giant (PushbackAll lifts it)      (0, +700)
#
# The shield rows used are DarkPrince 150, Recruit 94 and SkeletonWarrior 150
# (card_data_all), all on the declared Common curve.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import ALL_CARDS, Battle, resolve_card_row
from crsim.combat import DamageApplication, STANDARD_DAMAGE_QUERIES

FIREBALL = "FireballSpell"
LOG = "LogProjectileRolling"
FREEZE = 200000
BRIDGE_Y = 16000
LANE_Y = 17000
FIREBALL_PUSH = 1000
LOG_PUSH = 700
HIT = 100


def _battle_for(*cards):
    """A battle whose side 0 can play each card, with real MatchCard costs."""
    deck = (cards * 8)[:8]
    battle = Battle(decks=(deck, ("Knight",) * 8))
    side = battle.sides[0]
    side.elixir = 100000
    for slot, card in enumerate(cards):
        index = battle._deck_index(0, card)
        side.hand.slots[slot] = index
        side.deck[index].cost = battle._cost(card)
    return battle


def _frozen(battle, card, x=3500, y=LANE_Y):
    """A side-1 body that cannot walk; its displacement is the push."""
    battle._spawn(1, card, x, y, deploy_ms=FREEZE)
    unit = [u for u in battle.units if u.side == 1 and u.card == card][-1]
    unit.decay_step = 0
    if unit.hp is not None:
        unit.hp.decay_step = 0
    return unit


def _first_hit(battle, unit):
    """Steps to the tick the unit first loses HP or moves; returns before/after."""
    before = (unit.entity.x, unit.entity.y)
    hp = unit.hp.hit_points
    for _ in range(400):
        battle.step()
        if unit.hp.hit_points != hp or (unit.entity.x, unit.entity.y) != before:
            return before, (unit.entity.x, unit.entity.y)
    raise AssertionError("the hit never landed")


def _delta(before, after):
    return (after[0] - before[0], after[1] - before[1])


def _fireball_delta(unit, battle):
    if not battle.play_card(0, FIREBALL, 3500, 16500):
        raise AssertionError("the Fireball was refused")
    before, after = _first_hit(battle, unit)
    return _delta(before, after)


def _log_delta(unit, battle):
    if not battle.play_card(0, LOG, 3500, BRIDGE_Y):
        raise AssertionError("the Log was refused")
    before, after = _first_hit(battle, unit)
    return _delta(before, after)


class ShieldSeedTest(unittest.TestCase):
    """Unit.__init__ seeds the row's ShieldHitpoints at the body's level."""

    def _dark_prince(self, level):
        battle = Battle(levels=(level, level))
        battle._spawn(1, "DarkPrince", 9000, 14500)
        unit = [u for u in battle.units if u.side == 1 and u.card == "DarkPrince"][-1]
        unit.decay_step = 0
        unit.hp.decay_step = 0
        return battle, unit

    def test_dark_prince_shield_is_94_240_384_at_levels_1_11_16(self):
        # Re-pinned 2026-12 (real game > crforge): the shipped ShieldHitpoints
        # is the Common-rebased 94 (240 at level 11, the wiki's number); the
        # 2023 row's 150 gave 150 / 384 / 613.
        measured = {}
        for level in (1, 11, 16):
            _, unit = self._dark_prince(level)
            measured[level] = (unit.hp.shield, unit.hp.shield_maximum)
        self.assertEqual(measured, {1: (94, 94), 11: (240, 240),
                                    16: (384, 384)})

    def test_recruit_and_skeleton_warrior_seed_at_level_11(self):
        battle = Battle()
        seeded = {}
        for card in ("Recruit", "SkeletonWarrior"):
            battle._spawn(1, card, 9000, 14500)
            unit = [u for u in battle.units if u.side == 1 and u.card == card][-1]
            seeded[card] = (unit.hp.shield, unit.hp.shield_maximum)
        # SkeletonWarrior (Guards) shipped ShieldHitpoints 100 -> 256 at
        # level 11 (2026-12; the 2023 row's 150 gave 384).
        self.assertEqual(seeded, {"Recruit": (240, 240),
                                  "SkeletonWarrior": (256, 256)})

    def test_damage_drains_the_shield_before_hit_points(self):
        _, unit = self._dark_prince(11)
        hp = unit.hp.hit_points
        self.assertEqual((hp, unit.hp.shield), (1200, 240))   # shipped 94 (was 384)

        hits = 0
        while unit.hp.shield > 0:
            DamageApplication.damage(unit.hp, HIT, 0, 0, 0,
                                     STANDARD_DAMAGE_QUERIES)
            hits += 1
            # The hit that breaks the shield spends its excess in the shield,
            # not on the hit points (combat._subtract sets damage to 0).
            self.assertEqual(unit.hp.hit_points, hp)
            self.assertLess(hits, 10)

        self.assertEqual(hits, 3)             # ceil(240 / 100)
        self.assertEqual((unit.hp.hit_points, unit.hp.shield), (hp, 0))

        DamageApplication.damage(unit.hp, HIT, 0, 0, 0,
                                 STANDARD_DAMAGE_QUERIES)
        self.assertEqual(unit.hp.hit_points, hp - HIT)

    def test_hits_to_remove_at_each_level(self):
        # Shipped 94 base (2026-12; was 150: (150, 2), (384, 4), (613, 7)).
        expected = {1: (94, 1), 11: (240, 3), 16: (384, 4)}
        measured = {}
        for level, (shield, _) in expected.items():
            _, unit = self._dark_prince(level)
            hp = unit.hp.hit_points
            hits = 0
            while unit.hp.shield > 0:
                DamageApplication.damage(unit.hp, HIT, 0, 0, 0,
                                         STANDARD_DAMAGE_QUERIES)
                hits += 1
                self.assertEqual(unit.hp.hit_points, hp)
            measured[level] = (shield, hits)
        self.assertEqual(measured, expected)


class IgnorePushbackGateTest(unittest.TestCase):
    """The row flag, the NO_PUSHBACK tag/buff, and PushbackAll."""

    def test_an_ordinary_knight_takes_the_fireball_push(self):
        battle = _battle_for(FIREBALL)
        knight = _frozen(battle, "Knight")
        self.assertFalse(ALL_CARDS[resolve_card_row("Knight")]
                         .get("ignore_pushback"))
        self.assertEqual(_fireball_delta(knight, battle), (0, FIREBALL_PUSH))

    def test_the_no_pushback_tag_refuses_the_fireball_push(self):
        battle = _battle_for(FIREBALL)
        knight = _frozen(battle, "Knight")
        knight.entity.flags |= knight.entity.flag_bits.no_pushback
        self.assertEqual(_fireball_delta(knight, battle), (0, 0))

    def test_an_ignore_pushback_buff_refuses_the_fireball_push(self):
        battle = _battle_for(FIREBALL)
        knight = _frozen(battle, "Knight")
        knight.status_buffs["ImmuneToWeakPushback"] = (
            battle.time_ms + FREEZE, 1.0, 1.0)
        self.assertEqual(_fireball_delta(knight, battle), (0, 0))

    def test_the_giants_row_flag_refuses_the_fireball_push(self):
        battle = _battle_for(FIREBALL)
        giant = _frozen(battle, "Giant")
        self.assertTrue(ALL_CARDS[resolve_card_row("Giant")]["ignore_pushback"])
        self.assertEqual(_fireball_delta(giant, battle), (0, 0))

    def test_the_logs_pushback_all_still_pushes_the_giant_700(self):
        battle = _battle_for(LOG)
        giant = _frozen(battle, "Giant")
        self.assertTrue(ALL_CARDS[resolve_card_row("Giant")]["ignore_pushback"])
        self.assertEqual(_log_delta(giant, battle), (0, LOG_PUSH))


if __name__ == "__main__":
    unittest.main()
