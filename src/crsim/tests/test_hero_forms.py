# The hero-form split: a hero card summons the bodies its shipped spell lists.
# Ported from crforge CardRecords.listed / DeployCard.Listed / CardPlacement.place
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge).

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.card_data_all import HERO_CARD_PROJECTILES, HERO_CARDS, HERO_GROUP_CARDS
from crsim.replay_commands import plays_from_scenario
from crsim.tests import test_harness as harness


# Every hero card the shipped hero-form spell table summons, with the bodies a
# play makes at level 11 in an empty part of the arena. The card levels the
# scale: Common 11% per index gives the Tombstone dummy 999999 * 256 / 100 =
# 2559997 and the hero and passive monster 207 * 256 / 100 = 529.
# Re-pinned (review-4 R4-5): the cards are HERO_CARDS keys. "Barbarian" (a
# Barbarian Barrel sub-row) was taken for a card here and played a bare
# BarbLogBarbarianHero on its tile; the Barbarian Barrel's hero body stands at
# the end of its roll, and hero Goblins are four bodies on a formation, so
# neither is a one-tile play-tick split (test_hero_forms_breadth pins both).
HERO_PLAYS = (
    ("Balloon", ("BalloonHero",), (1676,)),
    ("Berserker", ("BerserkerHero",), (896,)),
    ("Bowler", ("BowlerHero",), (2081,)),
    ("DarkPrince", ("DarkPrinceHero",), (1200,)),
    ("ElectroWizard", ("ElectroWizardHero",), (714,)),
    ("EliteArcher", ("EliteArcherHero",), (529,)),
    ("Giant", ("GiantHero",), (3968,)),
    ("IceGolemite", ("IceGolemiteHero",), (1228,)),
    # The floating cube rides on him (SpawnAttach); riders take the lower id.
    # Re-pinned from ("IceWizardHero",): the generator dropped its SpawnCharacter.
    ("IceWizard", ("IceWizardHeroFloatingCube", "IceWizardHero"), (688, 688)),
    ("Knight", ("KnightHero",), (1766,)),
    ("MegaMinion", ("MegaMinionHero",), (837,)),
    ("MiniPekka", ("MiniPekkaHero",), (1390,)),
    ("Musketeer", ("MusketeerHero",), (721,)),
    ("Tombstone", ("TombstoneHero_visual_dummy", "TombstoneHero",
                   "TombstoneHero_Monster_Passive"),
     (2559997, 529, 529)),
    ("Valkyrie", ("ValkyrieHero",), (1907,)),
    ("Wizard", ("WizardHero",), (755,)),
)

# The dummy and the passive monster are scenery: the tombstone hero table gives
# them NO_DAMAGE, UNTARGETABLE, DISABLE_PHYSICAL_INTERACTIONS_WITH_OBJECTS and
# NO_CHECKCOLLISIONS, and neither is a champion.
UNTAKEABLE = frozenset(("TombstoneHero_visual_dummy", "TombstoneHero_broken_visual_dummy",
                        "TombstoneHero_Monster_Passive",
                        # the hero Ice Wizard's attached cube: a rider, no hero body
                        "IceWizardHeroFloatingCube"))

# A tile centre: play_card places through deploy_mask, which snaps the play
# there (was (9000, 5000), which it moved to (9500, 5500); one tile up, since
# the mask moves the 3x3 Tombstone footprint off (9500, 5500) to (9500, 6500)).
PLAY_X, PLAY_Y = 9500, 6500


def play_one(base, tick=5):
    """A battle with one hero card in hand, played at PLAY_X/PLAY_Y on ``tick``."""
    battle = Battle(decks=((base,), (base,)), levels=(11, 11), king_levels=(11, 11),
                    card_levels=({base: 11}, {base: 11}), heroes={base})
    battle.sides[0].elixir = 20 * 10000
    battle.sides[0].hand.slots = [0, -1, -1, -1]
    battle.sides[0].hand.queue = []
    for _ in range(tick):
        battle.step()
    before = [u for u in battle.units if u.kind not in ("king", "princess")]
    ok = battle.play_card(0, base, PLAY_X, PLAY_Y)
    after_play = [u for u in battle.units if u.kind not in ("king", "princess")]
    return battle, ok, before, after_play


class HeroFormSplitTest(unittest.TestCase):
    def test_the_hero_row_pairs_cover_the_shipped_hero_forms(self):
        # The table is derived from the shipped hero card table, so a new hero
        # card or a re-routed body fails here instead of silently going untested.
        pairs = {card: row for card, row in HERO_CARDS.items()
                 if card not in HERO_GROUP_CARDS and card not in HERO_CARD_PROJECTILES}
        self.assertEqual(len(pairs), len(HERO_PLAYS))
        for base, rows, _ in HERO_PLAYS:
            self.assertEqual(pairs.pop(base), rows[0] if len(rows) == 1 else rows[1])
        self.assertEqual(pairs, {})

    def test_every_hero_play_makes_exactly_the_shipped_bodies_on_the_play_tick(self):
        for base, rows, hps in HERO_PLAYS:
            with self.subTest(card=base):
                battle, ok, before, after_play = play_one(base)
                self.assertTrue(ok, base)
                self.assertEqual(before, [])
                # The bodies are made by the step that follows the play: nothing
                # of the card exists between play_card and that step.
                self.assertEqual(after_play, [])
                play_tick = battle.tick
                battle.step()
                bodies = [u for u in battle.units if u.kind not in ("king", "princess")]
                self.assertEqual(tuple(u.row for u in bodies), rows)
                self.assertEqual(tuple(u.hp.hit_points for u in bodies), hps)
                self.assertEqual(tuple(u.side for u in bodies), (0,) * len(rows))
                self.assertEqual(tuple(u.level for u in bodies), (11,) * len(rows))
                self.assertEqual(tuple((u.entity.x, u.entity.y) for u in bodies),
                                 ((PLAY_X, PLAY_Y),) * len(rows))
                # Consecutive ids from the play, in list order, and the first body
                # is made on the play tick's step (the step that advanced the tick).
                self.assertEqual(tuple(u.id for u in bodies),
                                 tuple(range(bodies[0].id, bodies[0].id + len(rows))))
                self.assertEqual(bodies[0].id, battle.next_id - len(rows))
                self.assertEqual(play_tick, 5)
                self.assertEqual(battle.tick, play_tick + 1)
                for unit in bodies:
                    # The passive monster carries the Tomb Queen's button.
                    button = (unit.row not in UNTAKEABLE
                              or unit.row == "TombstoneHero_Monster_Passive")
                    self.assertEqual(unit.hero_form, button)
                    self.assertEqual(unit.ability_charges, 1 if button else 0)
                # A rider is untargetable through its UNTARGETABLE tag (riders._ride).
                from crsim.entity import has_flag
                self.assertEqual([u.row for u in bodies if u.entity.targetable
                                  and not has_flag(u.entity, "UNTARGETABLE")],
                                 [u.row for u in bodies if u.row not in UNTAKEABLE])

    def test_the_tombstone_trio_at_tick_192(self):
        battle, frames, scenario, id_to_name = harness.replay_battle("scripted_ladder", 11)
        plays, abilities = plays_from_scenario(frames, scenario, id_to_name)
        for tick in range(193):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
                self.assertTrue(battle.play_card(side, card, x, y), (tick, card))
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            if tick:
                battle.step(continue_after_end=True)

        recorded = {e["id"]: (e["row"], e["hp"], e["side"], e["state"], e["x"], e["y"])
                    for e in frames[192]["entities"]
                    if e["id"] in (5000011, 5000012, 5000013)}
        self.assertEqual(recorded, {
            5000011: ("TombstoneHero_visual_dummy", 2559997, 0, 4, 3500, 9500),
            5000012: ("TombstoneHero", 529, 0, 4, 3500, 9500),
            5000013: ("TombstoneHero_Monster_Passive", 529, 0, 4, 3500, 9500),
        })
        ours = {u.id: (u.row, u.hp.hit_points, u.side, u.entity.state,
                       u.entity.x, u.entity.y)
                for u in battle.units if u.id in (5000011, 5000012, 5000013)}
        self.assertEqual(ours, recorded)

        # The scenery keeps the recorded positions through the following ticks;
        # only the hero takes damage (and the monster mirrors it later).
        for tick in (193, 194, 195):
            for side, card, x, y in plays.get(tick, []):
                battle.sides[side].hand.slots[0] = battle._deck_index(side, card)
                battle.play_card(side, card, x, y)
            for unit_id in abilities.get(tick, []):
                battle.activate_ability(unit_id)
            battle.step(continue_after_end=True)
            positions = {u.id: (u.entity.x, u.entity.y) for u in battle.units
                         if u.id in (5000011, 5000012, 5000013)}
            self.assertEqual(positions, {5000011: (3500, 9500),
                                         5000012: (3500, 9500),
                                         5000013: (3500, 9500)})
            self.assertEqual([u.row for u in battle.units
                              if u.id in (5000011, 5000012, 5000013)],
                             ["TombstoneHero_visual_dummy", "TombstoneHero",
                              "TombstoneHero_Monster_Passive"])


if __name__ == "__main__":
    unittest.main()
