"""The Mirror repeats the side's last card at the point it is played.

Ported from crforge core/src/main/java/org/crforge/core/battle/match/
LadderMatch.java:1119-1171, MatchSide.java:388-398 and MirrorItem.java @
1f4243c4aec474199ba83edc329b651686c350c6:

* the item's cost is the Mirror's ManaCost (1) plus the repeated card's, at
  most MAX_MANA (10);
* a Mirror never replaces the side's last card, so a Mirror after a Mirror
  repeats the same card again;
* with no last card the play is refused with nothing spent and the hand
  untouched;
* the card repeated is MatchSide.lastPlayedCopy(), the copy of the last card
  the king's visit makes at the end of each step (MatchSide.visit), so a card
  played in the same step as the Mirror is not yet repeated;
* the repeat is placed at the Mirror's level field plus MIRROR_LEVEL_OFFSET
  (1): one level above the Mirror (LadderMatch.mirrorItem:1154-1159);
* Standard1v1Battle.runMirror pays through place()'s success callback, so a
  repeat refused by its placement spends and cycles nothing.

The repeated card is resolved through ``Battle.play_card``'s own effect path.
The deck's Fireball row (``FireballSpell``) is the one the recordings use: 688
to a troop and 159 to a princess tower at level 11; a level-11 Mirror repeats
it at level 12, 755 and 174 (measured from a direct level-12 play).
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, MAX_MANA
from crsim.card_data_all import cost

LEVEL = 11
# Tile centres on the right half: Battle.play_card places every play through
# deploy_mask (crforge CardPlacement.place), which snaps a troop to its tile
# centre and moves a ground troop on the left half 1 unit left (the symmetrical
# snap), and lands a spell on its tile centre.  These points land unmoved.  The
# second Mirror's tile is two tiles from the first so the two Knights do not
# push each other apart in the steps the test runs.
TILE = (9500, 14500)
MIRROR_TILE = (12500, 14500)
SECOND_MIRROR_TILE = (14500, 14500)
# A point the map check refuses (MapCheck code 0x13: the river), so the
# repeated Knight is refused by its placement, not moved.
REFUSED_TILE = (9000, 16000)

# The Hog Cycle deck's Fireball row, and its level-11 measured effects.
FIREBALL = "FireballSpell"
# 688 since 2026-12: the curated 2023 Rare 325 row reads the shipped Common
# 269 (real game > crforge; wiki 688). Was 689; the recordings are crforge's.
FIREBALL_TROOP_DAMAGE = 688
FIREBALL_TOWER_DAMAGE = 159
# A level-11 Mirror repeats at level 12 (MIRROR_LEVEL_OFFSET 1); measured from a
# direct play of the same row with levels=(12, 12).
MIRRORED_FIREBALL_TROOP_DAMAGE = 755   # Common 269 at level 12 (was 757 on the 2023 Rare row)
MIRRORED_FIREBALL_TOWER_DAMAGE = 174   # -77 of 755 (was 175 on the 2023 row)
KNIGHT_HP_11 = 1766
KNIGHT_HP_12 = 1938

# A frozen body neither walks nor attacks while the spells resolve.
FREEZE_MS = 200000

KNIGHT_DECK = (("Knight", "Mirror") * 4, ("Knight",) * 8)
FIREBALL_DECK = ((FIREBALL, "Mirror", FIREBALL, "Mirror",
                  FIREBALL, "Mirror", FIREBALL, "Mirror"), ("Knight",) * 8)


def _battle(decks=KNIGHT_DECK):
    return Battle(decks=decks, levels=(LEVEL, LEVEL))


def _elixir(battle, side=0, whole=100):
    battle.sides[side].elixir = whole * 10000


def _hand(battle, side=0, slots=(0, 1, 2, 3)):
    """Puts the named deck indices in the hand and the rest in the queue."""
    battle.sides[side].hand.slots = list(slots)
    battle.sides[side].hand.queue = [i for i in range(len(battle.sides[side].deck))
                                     if i not in slots]
    battle.sides[side].hand.cooldown_ms = 0


def _frozen(battle, side, card, x, y):
    battle._spawn(side, card, x, y, wait_ms=FREEZE_MS)
    return [u for u in battle.units if u.side == side and u.card == card][-1]


def _step(battle, ticks=80):
    for _ in range(ticks):
        battle.step()


class MirrorTest(unittest.TestCase):
    """The Mirror's repeat, refusal, cost and cycling."""

    def test_a_mirror_first_is_refused_without_spending_or_cycling(self):
        battle = _battle()
        _elixir(battle)
        _hand(battle)
        side = battle.sides[0]
        before = (side.elixir, list(side.hand.slots), list(side.hand.queue),
                  side.spent, list(battle.plays), list(battle.pending_spawns),
                  list(battle.pending_spells))
        # The Mirror is playable in the hand and affordable at its own cost,
        # but there is no last card to repeat.
        self.assertTrue(battle.can_play(0, "Mirror"))
        self.assertFalse(battle.play_card(0, "Mirror", TILE[0], TILE[1]))
        self.assertEqual((side.elixir, side.hand.slots, side.hand.queue,
                          side.spent, battle.plays, battle.pending_spawns,
                          battle.pending_spells), before)
        self.assertIsNone(side.last_played)

    def test_a_mirror_after_fireball_deals_the_fireballs_damage_at_the_tile(self):
        # The direct play is the level-11 measurement the Mirror must repeat.
        direct = _battle(FIREBALL_DECK)
        _elixir(direct)
        _hand(direct)
        target = _frozen(direct, 1, "Knight", TILE[0], TILE[1])
        before = target.hp.hit_points
        self.assertTrue(direct.play_card(0, FIREBALL, TILE[0], TILE[1]))
        _step(direct)
        direct_damage = before - target.hp.hit_points
        self.assertEqual(direct_damage, FIREBALL_TROOP_DAMAGE)

        # The Mirror's copy on the same tile, after the first hit is reset.
        mirrored = _battle(FIREBALL_DECK)
        _elixir(mirrored)
        _hand(mirrored)
        target = _frozen(mirrored, 1, "Knight", TILE[0], TILE[1])
        self.assertTrue(mirrored.play_card(0, FIREBALL, TILE[0], TILE[1]))
        _step(mirrored)
        target.hp.hit_points = target.hp.maximum
        elixir_before = mirrored.sides[0].elixir
        self.assertTrue(mirrored.play_card(0, "Mirror", TILE[0], TILE[1]))
        # The item's cost: Fireball's 4 plus the Mirror's 1.
        self.assertEqual(elixir_before - mirrored.sides[0].elixir,
                         (cost(FIREBALL) + cost("Mirror")) * 10000)
        _step(mirrored)
        # Was FIREBALL_TROOP_DAMAGE (688, the card's own level 11): the item
        # plays it at the Mirror's level + MIRROR_LEVEL_OFFSET, level 12.
        self.assertEqual(target.hp.maximum - target.hp.hit_points,
                         MIRRORED_FIREBALL_TROOP_DAMAGE)
        self.assertEqual(mirrored.plays[-1][2], "Mirror")
        self.assertEqual(mirrored.sides[0].last_played.name, FIREBALL)

    def test_a_mirror_after_fireball_deals_the_crown_tower_share(self):
        battle = _battle(FIREBALL_DECK)
        _elixir(battle)
        _hand(battle)
        tower = [u for u in battle.units if u.side == 1 and u.kind == "princess"][0]
        self.assertTrue(battle.play_card(0, FIREBALL, tower.entity.x, tower.entity.y))
        _step(battle)
        tower.hp.hit_points = tower.hp.maximum
        self.assertTrue(battle.play_card(0, "Mirror", tower.entity.x, tower.entity.y))
        _step(battle)
        # Was FIREBALL_TOWER_DAMAGE (159): repeated at level 12.
        self.assertEqual(tower.hp.maximum - tower.hp.hit_points,
                         MIRRORED_FIREBALL_TOWER_DAMAGE)

    def test_a_mirror_after_a_troop_spawns_that_body_at_the_tile(self):
        battle = _battle()
        _elixir(battle)
        _hand(battle)
        self.assertTrue(battle.play_card(0, "Knight", TILE[0], TILE[1]))
        _step(battle, 1)      # the king's visit copies the last card
        self.assertTrue(battle.play_card(0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]))
        _step(battle, 2)
        knights = {(u.entity.x, u.entity.y): u.hp.maximum for u in battle.units
                   if u.side == 0 and u.card == "Knight"}
        self.assertEqual(sorted(knights), sorted([TILE, MIRROR_TILE]))
        # The copy is one level above the Mirror (level 12), the original 11.
        self.assertEqual(knights[TILE], KNIGHT_HP_11)
        self.assertEqual(knights[MIRROR_TILE], KNIGHT_HP_12)
        # The original body is still the one the Mirror repeated.
        self.assertEqual(battle.sides[0].last_played.name, "Knight")

    def test_a_mirror_in_the_step_of_the_last_play_does_not_see_it(self):
        # lastPlayedCopy is refreshed by the king's visit at the end of each
        # step; a Mirror given in the same step as the side's first play has
        # nothing to repeat yet and is refused with nothing spent or cycled.
        battle = _battle()
        _elixir(battle)
        _hand(battle)
        side = battle.sides[0]
        self.assertTrue(battle.play_card(0, "Knight", TILE[0], TILE[1]))
        self.assertEqual(side.last_played.name, "Knight")
        self.assertIsNone(side.last_played_copy)
        spent, slots = side.spent, list(side.hand.slots)
        self.assertIsNone(battle.play_cost(0, "Mirror"))
        self.assertFalse(battle.play_card(0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]))
        self.assertEqual((side.spent, side.hand.slots), (spent, slots))
        _step(battle, 1)
        self.assertEqual(side.last_played_copy.name, "Knight")
        self.assertEqual(battle.play_cost(0, "Mirror"), 4)
        self.assertTrue(battle.play_card(0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]))

    def test_a_mirror_repeats_the_copy_not_a_play_of_the_same_step(self):
        # Fireball, a step, then Knight and the Mirror in one step: the copy is
        # still the Fireball, so the Mirror charges 1 + 4 and casts a Fireball.
        battle = _battle(((FIREBALL, "Mirror", "Knight", "Mirror",
                           FIREBALL, "Mirror", "Knight", "Mirror"), ("Knight",) * 8))
        _elixir(battle)
        _hand(battle)
        side = battle.sides[0]
        self.assertTrue(battle.play_card(0, FIREBALL, TILE[0], TILE[1]))
        _step(battle, 1)
        self.assertTrue(battle.play_card(0, "Knight", TILE[0], TILE[1]))
        before = side.spent
        self.assertTrue(battle.play_card(0, "Mirror", TILE[0], TILE[1]))
        self.assertEqual(side.spent - before, (cost(FIREBALL) + 1) * 10000)
        self.assertEqual([entry[2] for entry in battle.pending_spawns
                          if entry[2] == FIREBALL], [FIREBALL])

    def test_a_mirror_whose_repeat_is_refused_by_placement_costs_nothing(self):
        # runMirror pays through place()'s success callback: a Knight repeated
        # onto the river is refused by the placement's map check and the
        # Mirror is neither charged nor cycled.  (Was (9000, 24000), the enemy
        # half: crforge accepts that drop and moves it back to the own half, so
        # it no longer exercises a refusal.)
        battle = _battle()
        _elixir(battle)
        _hand(battle)
        side = battle.sides[0]
        self.assertTrue(battle.play_card(0, "Knight", TILE[0], TILE[1]))
        _step(battle, 1)
        before = (side.elixir, side.spent, list(side.hand.slots),
                  list(side.hand.queue), list(battle.plays))
        self.assertFalse(battle.can_place_troop(0, *REFUSED_TILE, card="Knight"))
        self.assertFalse(battle.play_card(0, "Mirror", *REFUSED_TILE))
        self.assertEqual((side.elixir, side.spent, side.hand.slots,
                          side.hand.queue, battle.plays), before)

    def test_a_mirror_after_a_mirror_repeats_the_same_card(self):
        battle = _battle()
        _elixir(battle)
        _hand(battle)
        self.assertTrue(battle.play_card(0, "Knight", TILE[0], TILE[1]))
        _step(battle, 1)
        self.assertTrue(battle.play_card(0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]))
        self.assertTrue(battle.play_card(0, "Mirror",
                                         SECOND_MIRROR_TILE[0], SECOND_MIRROR_TILE[1]))
        _step(battle, 2)
        knights = [(u.entity.x, u.entity.y) for u in battle.units
                   if u.side == 0 and u.card == "Knight"]
        self.assertEqual(sorted(knights),
                         sorted([TILE, MIRROR_TILE, SECOND_MIRROR_TILE]))
        self.assertEqual([play[2] for play in battle.plays],
                         ["Knight", "Mirror", "Mirror"])
        # Neither Mirror replaced the last card.
        self.assertEqual(battle.sides[0].last_played.name, "Knight")
        # Knight 3, then 4 for each Mirror.
        self.assertEqual(battle.sides[0].spent, (3 + 4 + 4) * 10000)

    def test_a_mirror_pays_the_last_cards_cost_plus_one_and_cycles(self):
        battle = _battle()
        _elixir(battle)
        _hand(battle)
        side = battle.sides[0]
        self.assertTrue(battle.play_card(0, "Knight", TILE[0], TILE[1]))
        _step(battle, 1)
        self.assertTrue(battle.play_card(0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]))
        self.assertEqual(side.spent, (3 + 4) * 10000)
        self.assertEqual(battle.plays, [
            (0, 0, "Knight", TILE[0], TILE[1]),
            (50, 0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]),
        ])
        # Both cards left their slots for the back of the queue, Knight first.
        self.assertEqual(side.hand.slot_of(0), -1)
        self.assertEqual(side.hand.slot_of(1), -1)
        self.assertEqual(side.hand.queue[-2:], [0, 1])

    def test_a_mirror_is_refused_when_the_item_cost_is_not_covered(self):
        battle = _battle()
        _hand(battle)
        battle.sides[0].elixir = 6 * 10000
        self.assertTrue(battle.play_card(0, "Knight", TILE[0], TILE[1]))
        _step(battle, 1)
        # Knight 3 leaves 3; the Mirror costs 4, though its own cost is 1.
        side = battle.sides[0]
        slots = list(side.hand.slots)
        plays = list(battle.plays)
        self.assertEqual(side.whole_elixir(), 3)
        self.assertTrue(battle.can_play(0, "Mirror"))
        self.assertFalse(battle.play_card(0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]))
        self.assertEqual(side.whole_elixir(), 3)
        self.assertEqual(side.hand.slots, slots)
        self.assertEqual(battle.plays, plays)

    def test_the_item_cost_is_capped_at_max_mana(self):
        battle = _battle((("ThreeMusketeers", "Mirror") * 4, ("Knight",) * 8))
        _elixir(battle)
        _hand(battle)
        self.assertTrue(battle.play_card(0, "ThreeMusketeers", TILE[0], TILE[1]))
        _step(battle, 1)
        self.assertTrue(battle.play_card(0, "Mirror", MIRROR_TILE[0], MIRROR_TILE[1]))
        # Three Musketeers 9 + Mirror 1 would be 10, which is already the cap.
        self.assertEqual(battle.sides[0].spent, (9 + MAX_MANA) * 10000)


if __name__ == "__main__":
    unittest.main()
