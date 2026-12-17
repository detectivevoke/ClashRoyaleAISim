# The card-name contract the perception bridge depends on.
#
# The vision stack sends either a numeric card id or a client display name. Both
# must land on exactly one row, and a caller must be able to tell a card from a
# non-card (a tower, a spell effect) without catching a bare KeyError.
#
# Rewritten after the resolution audit: the audit first pinned the *broken*
# behaviour (ids that returned None, ten rows that raised KeyError, 46 display
# names that did not resolve, 26 body rows priced at the 99 sentinel). Those were
# fixed, so this file now pins the contract instead.

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim.battle import Battle
from crsim.card_data_all import ALIASES, CARDS, PROJECTILES, SPELLS, SPELL_CARDS
from crsim.card_data_all import cost, normalize, resolve


def shipped_cards():
    """Every (id, name, englishName) in the shipped client tables."""
    B._load_card_ids()
    import json
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))), "crsim", "data", "legacy", "gamedata.json")
    with open(path, encoding="utf-8") as stream:
        gamedata = json.load(stream)
    return [c for c in gamedata["items"]["spells"] if c.get("name")]


class ResolutionTest(unittest.TestCase):
    def test_resolve_is_idempotent(self):
        for name in ALIASES:
            self.assertEqual(resolve(resolve(name)), resolve(name), name)

    def test_normalize_drops_case_and_punctuation(self):
        self.assertEqual(normalize("Hog Rider"), "hogrider")
        self.assertEqual(normalize("P.E.K.K.A"), "pekka")
        self.assertEqual(resolve("hog rider"), resolve("Hog Rider"))

    def test_every_shipped_display_name_resolves_to_a_row(self):
        """A display name the detector emits must not pass through unchanged."""
        missing = []
        for card in shipped_cards():
            english = card.get("englishName")
            if not english:
                continue
            target = resolve(english)
            known = (target in CARDS or target in PROJECTILES or target in SPELLS
                     or target in SPELL_CARDS)
            if target == english and not known:
                missing.append((english, target))
        self.assertEqual(missing, [], "display names with no row: %r" % (missing[:10],))


class RoundTripTest(unittest.TestCase):
    def test_every_shipped_card_round_trips_id_and_name(self):
        """card_id(card_name(id)) == id, and the row keeps its own identity."""
        problems = []
        for card in shipped_cards():
            cid = card["id"]
            try:
                name = B.card_name(cid)
                back = B.card_id(name)
            except KeyError as error:
                problems.append((cid, card["name"], str(error)))
                continue
            if back != cid:
                problems.append((cid, card["name"], name, back))
        self.assertEqual(problems, [], "round-trip failures: %r" % (problems[:10],))

    def test_card_id_raises_rather_than_answering_none(self):
        with self.assertRaises(KeyError):
            B.card_id("NotACard")
        with self.assertRaises(KeyError):
            B.card_id(999999999)

    def test_a_multi_body_card_keeps_its_own_id(self):
        # 26000041 is GoblinGang, not the Goblin body it summons.
        self.assertEqual(B.card_name(26000041), "GoblinGang")
        self.assertEqual(B.card_id("GoblinGang"), 26000041)

    def test_a_tower_row_has_no_card_id(self):
        with self.assertRaises(KeyError):
            B.card_id("PrincessTower")
        self.assertIsNone(B._safe_card_id("PrincessTower"))


class CostTest(unittest.TestCase):
    def test_every_shipped_card_has_a_real_cost(self):
        bad = [(c["name"], cost(c["name"])) for c in shipped_cards()
               if cost(c["name"]) == 99 and not c["name"].startswith("King_")]
        self.assertEqual(bad, [], "cards priced at the 99 sentinel: %r" % (bad[:10],))

    def test_a_body_row_is_priced_by_the_card_that_summons_it(self):
        # These rows are reached by alias and used to answer the 99 sentinel.
        self.assertEqual(cost("Skeleton"), 1)
        self.assertEqual(cost("Ram"), 5)
        self.assertEqual(cost("GoblinHut_Rework"), 4)

    # Costs the real game changed after this 2023 catalogue (real game > the
    # 2023 dump; generate_card_data.py REAL_CARD_COST_OVERRIDES): Void was
    # reworked to 5 elixir on 2026-08-04.
    REAL_COST_CHANGES = {"DarkMagic": (3, 5)}

    def test_costs_match_the_shipped_table(self):
        for card in shipped_cards():
            if card.get("manaCost") is not None:
                if card["name"] in self.REAL_COST_CHANGES:
                    old, new = self.REAL_COST_CHANGES[card["name"]]
                    self.assertEqual(card["manaCost"], old, card["name"])
                    self.assertEqual(cost(card["name"]), new, card["name"])
                    continue
                self.assertEqual(cost(card["name"]), card["manaCost"], card["name"])


class RowSpawnTest(unittest.TestCase):
    # Rows with no combat data at all: visual dummies and support "tower loadout"
    # cards that are not deployable in a battle. They are documented, not swept.
    DOCUMENTED_UNSPAWNABLE = {
        "TriWizards", "SuperKnight", "SkeletonWarriors_SpookyChess",
        "GoblinRocketSilo", "Cannoneer", "goblinstein", "Goblinstein",
        # A tower-loadout row: DaggerDuchess resolves to King_KnifeTowers, which
        # has no battle stats.
        "DaggerDuchess", "King_KnifeTowers",
    }
    DOCUMENTED_UNINJECTABLE = {
        "King_PrincessTowers", "King_CannonTowers", "King_KnifeTowers",
        "King_ChefTowers",
    } | DOCUMENTED_UNSPAWNABLE

    def test_every_row_spawns_or_is_documented(self):
        """Every row a shipped card resolves to must construct."""
        reachable = {resolve(card["name"]) for card in shipped_cards()} & set(CARDS)
        failures = []
        for row in sorted(reachable):
            if row in self.DOCUMENTED_UNSPAWNABLE:
                continue
            battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
            battle.step()
            try:
                battle._spawn(0, row, 9000, 16000)
            except Exception as error:  # noqa: BLE001 - report, do not crash the sweep
                failures.append((row, type(error).__name__, str(error)))
        self.assertEqual(failures, [], "rows that will not construct: %r" % (failures[:10],))

    def test_a_support_row_with_no_sight_still_constructs(self):
        # GoblinHut_Rework / the visual dummies omit sight_range and load_time;
        # Unit now reads them with a default instead of raising KeyError.
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8))
        battle.step()
        battle._spawn(0, "GoblinHut_Rework", 9000, 16000)
        hut = [u for u in battle.units if u.card == "GoblinHut_Rework"][0]
        self.assertGreater(hut.config.sight_range, 0)


class PlayCardNameTest(unittest.TestCase):
    """play_card accepts the display names the vision stack sends."""

    def _battle(self, deck):
        battle = Battle(decks=((deck,) * 8, ("Knight",) * 8))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, deck)
        return battle

    def test_a_display_name_plays_the_row_its_deck_slot_holds(self):
        battle = self._battle("LogProjectileRolling")
        self.assertTrue(battle.play_card(0, "The Log", 9000, 16000))
        battle.step()
        self.assertEqual(len(battle.projectiles), 1)

    def test_a_display_name_for_a_body_card_plays(self):
        battle = self._battle("GoblinBarrel")
        self.assertTrue(battle.play_card(0, "Goblin Barrel", 9000, 16000))

    def test_an_unknown_display_name_does_not_play(self):
        battle = self._battle("Knight")
        self.assertFalse(battle.play_card(0, "NotACard", 9000, 16000))


class BridgeInjectTest(unittest.TestCase):
    def test_inject_accepts_every_shipped_card_name(self):
        failures = []
        for card in shipped_cards():
            if card["name"] in RowSpawnTest.DOCUMENTED_UNINJECTABLE:
                continue
            bridge = B.Bridge()
            try:
                bridge.inject(0, card["name"], 9000, 16000)
            except Exception as error:  # noqa: BLE001
                failures.append((card["name"], type(error).__name__, str(error)))
        self.assertEqual(failures, [], "names inject rejects: %r" % (failures[:10],))

    def test_inject_of_an_unknown_name_names_the_card(self):
        bridge = B.Bridge()
        with self.assertRaises(KeyError) as caught:
            bridge.inject(0, "NotACard", 9000, 16000)
        self.assertIn("NotACard", str(caught.exception))

    def test_inject_of_a_spell_does_not_create_a_body(self):
        bridge = B.Bridge()
        bridge.inject(0, "Zap", 9000, 16000)
        self.assertEqual([u for u in bridge.battle.units if u.card == "Zap"], [])


if __name__ == "__main__":
    unittest.main()
