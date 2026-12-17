# The engine-side vision <-> crsim contract disagreements, fixed in new modules.
#
# docs/CONTRACT.md D2, D3, D5, D9 (engine remainder) and D10.  The logic is in
# crsim/card_aliases.py, crsim/fold_formation.py and crsim/fold_checks.py; the
# bridge.py / sim_bridge.py hooks that route the fold through them are
# applied.  The module tests exercise the new
# modules directly; BridgeContractTest runs the fold through crsim.bridge.

import copy
import hashlib
import json
import math
import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.dirname(os.path.dirname(_HERE))
_REPO = os.path.dirname(_SRC)
sys.path.insert(0, _SRC)

from crsim import bridge as B  # noqa: E402
from crsim import card_aliases as A  # noqa: E402
from crsim import fold_checks as C  # noqa: E402
from crsim import fold_formation as F  # noqa: E402
from crsim.battle import Battle  # noqa: E402
from crsim.card_data_all import ALIASES, CARDS, OVERRIDES  # noqa: E402


# The engine's default deck and the vision keys of the same deck
# (vision/tests/test_sim_contract.py DEFAULT_DECK / VISION_HOG_KEYS).
DEFAULT_DECK = ["HogRider", "Knight", "Musketeer", "IceSpirits", "Skeleton",
                "Cannon", "FireballSpell", "LogProjectileRolling"]
VISION_HOG_KEYS = ["hog-rider", "musketeer", "cannon", "knight", "skeletons",
                   "ice-spirit", "the-log", "fireball"]

# Every spelling whose play row the canonical resolution changes, with the row
# `Bridge.inject` places today and the row it places through card_aliases.
# Anything else in the corpus must be unchanged (no other pin can move).
CHANGED_PLAY_ROWS = {
    "the-log": ("Log", "LogProjectileRolling"),                       # D2
    "thelog": ("Log", "LogProjectileRolling"),
    "royal-recruits": ("SkeletonWarriors_SpookyChess", "Recruit"),    # D9
    "royalrecruits": ("SkeletonWarriors_SpookyChess", "Recruit"),
    "Royal Recruits": ("SkeletonWarriors_SpookyChess", "Recruit"),
    # "ronin" left 2026-12-02 (new-cards merge): the generator aliases the spelling
    # to the Ronin row, as it does "minion-giant".
    # "minion-giant" left 2026-12-02 (data-shipped): the generator resolves the
    # Minion Giant display name, so the spelling plays its own catalogue row.
    "goblin-brawler": ("goblin-brawler", "GoblinBrawler"),
    "baby-goblin": ("baby-goblin", "BabyGoblin"),
    "lightning": ("GlobalLightning", "Lightning"),                    # wrong card
    "clone": ("GlobalClone", "Clone"),
}


def _vision_modules():
    """(events, spawn, DATASET_CLASSES) from the vision tree, or None."""
    vision = os.path.join(_REPO, "vision")
    if not os.path.isdir(os.path.join(vision, "harness")):
        return None
    if vision not in sys.path:
        sys.path.insert(0, vision)
    try:
        from harness import events, spawn
        from harness.dataset_classes import DATASET_CLASSES
    except Exception:  # pragma: no cover - a vision dependency is missing
        return None
    return events, spawn, DATASET_CLASSES


VISION = _vision_modules()


def _desync(tick):
    """A board-neutral line that advances the fold to `tick`."""
    return {"t": "desync", "tick": tick, "predicted": 0, "observed": 0}


# ---------------------------------------------------------------------------
# card_aliases (D2, D5, D9)
# ---------------------------------------------------------------------------

class CardAliasesTest(unittest.TestCase):

    def test_every_spelling_of_the_log_places_the_rolling_row(self):
        """D2: one card, one row; the display name's row since OVERRIDES."""
        for spelling in ("the-log", "The Log", "thelog", "the_log",
                         "LogProjectileRolling"):
            self.assertEqual(A.play_row(spelling), "LogProjectileRolling", spelling)
        # An explicit row and a numeric id keep their own identity
        # (bridge.card_name's documented rule), so row-level pins stay put.
        self.assertEqual(A.play_row("Log"), "Log")
        self.assertEqual(A.play_row(28000011), "Log")

    def test_only_the_documented_spellings_change_row(self):
        names_by_id, ids_by_name, by_english, _normal = A._load()
        corpus = set(ALIASES) | set(OVERRIDES) | set(CARDS) | set(ids_by_name)
        corpus |= set(by_english)
        if VISION is not None:
            _events, spawn, classes = VISION
            for key in classes:
                corpus.add(key)
                card = spawn.card_for_class(key)
                if card:
                    corpus.add(card)
        changed = {}
        for spelling in corpus:
            try:
                old = A.legacy_play_row(spelling)
            except KeyError:
                old = KeyError
            new = A.play_row(spelling)
            if old != new:
                changed[spelling] = (old, new)
        self.assertEqual(changed, {k: v for k, v in CHANGED_PLAY_ROWS.items()
                                   if k in corpus})

    def test_shipped_card_prefers_the_base_card(self):
        self.assertEqual(A.shipped_card("royal-recruits"), "RoyalRecruits")
        self.assertEqual(A.shipped_card("Royal Recruits"), "RoyalRecruits")
        self.assertEqual(A.shipped_card("lightning"), "Lightning")
        self.assertEqual(A.shipped_card("skeleton-army"), "SkeletonArmy")
        self.assertEqual(A.shipped_card("elite-barbarians"), "AngryBarbarians")
        self.assertEqual(A.shipped_card("guards"), "SkeletonWarriors")
        self.assertEqual(A.shipped_card("zappies"), "MiniSparkys")
        self.assertEqual(A.shipped_card(26000012), "SkeletonArmy")
        self.assertEqual(A.shipped_card("FireballSpell"), "Fireball")
        self.assertEqual(A.shipped_card("LogProjectileRolling"), "Log")
        self.assertIsNone(A.shipped_card("Recruit"))
        self.assertIsNone(A.shipped_card("not-a-card"))
        self.assertIsNone(A.shipped_card(True))

    def test_every_vision_deck_key_names_its_default_deck_row(self):
        """D5: each key of the Hog deck addresses exactly its own deck row."""
        for key in VISION_HOG_KEYS:
            matches = [row for row in DEFAULT_DECK if A.same_card(row, key)]
            self.assertEqual(len(matches), 1, (key, matches))
        for spelling, row in (("Fireball", "FireballSpell"), ("fireball", "FireballSpell"),
                              ("The Log", "LogProjectileRolling"),
                              ("the-log", "LogProjectileRolling"), ("Log", "LogProjectileRolling"),
                              ("skeletons", "Skeleton"), ("Skeletons", "Skeleton"),
                              ("ice-spirit", "IceSpirits"), (26000000, "Knight")):
            self.assertTrue(A.same_card(row, spelling), (spelling, row))

    def test_two_different_cards_never_share_a_slot(self):
        """`set_hand` matched rows, so a Skeleton Army key filled a Skeletons slot."""
        self.assertFalse(A.same_card("Skeletons", "skeleton-army"))
        self.assertFalse(A.same_card("Skeleton", "skeleton-army"))
        self.assertFalse(A.same_card("Fireball", "the-log"))
        self.assertFalse(A.same_card("Knight", "not-a-card"))

    def test_the_d9_board_rows_have_shipped_stats(self):
        for key, row in A.BOARD_ROWS.items():
            self.assertIn(row, CARDS, key)
            self.assertGreater(CARDS[row].get("hitpoints", 0), 0, key)
            self.assertEqual(A.play_row(key), row)


# ---------------------------------------------------------------------------
# fold_formation (D3)
# ---------------------------------------------------------------------------

FORMATION_CARDS = ["SkeletonArmy", "Skeletons", "Skeleton", "Minions", "MinionHorde",
                   "GoblinGang", "RoyalRecruits", "ThreeMusketeers", "Barbarians",
                   "Rascals", "RoyalHogs", "Wallbreakers", "Bats", "SkeletonDragons",
                   "SpearGoblins", "Goblins", "Archer", "AngryBarbarians",
                   "SkeletonWarriors", "MiniSparkys", "SuperArcher"]
FILLER = ["Knight", "Musketeer", "Cannon", "HogRider", "IceSpirits", "Zap", "Arrows"]
POINTS = ((0, 9000, 8000), (1, 9000, 24000), (0, 3500, 12500), (1, 14500, 19500))


class FormationTest(unittest.TestCase):

    def test_the_formation_is_play_cards_body_for_body(self):
        """Pinned against `Battle.play_card`'s own placement (crforge
        CardPlacement.java:173-215, Formation.java:66-157 @ 1f4243c4)."""
        for card in FORMATION_CARDS:
            for team, x, y in POINTS:
                with self.subTest(card=card, team=team, x=x, y=y):
                    deck = [card] + FILLER
                    battle = Battle(seed=7, decks=[deck, deck])
                    battle.sides[team].elixir = 100000
                    battle.sides[team].hand.slots[0] = battle._deck_index(team, card)
                    before = len(battle.pending_spawns)
                    self.assertTrue(battle.play_card(team, card, x, y))
                    played = [(A.resolve_row(e[2]), e[3], e[4], e[6])
                              for e in battle.pending_spawns[before:]]
                    mine = [(A.resolve_row(n), px, py, w)
                            for n, px, py, w in F.formation(battle, team, card, x, y)]
                    self.assertEqual(mine, played)

    @unittest.skipIf(VISION is None, "vision/harness is not in this tree")
    def test_every_vision_multi_unit_card_is_a_formation(self):
        events, _spawn, _classes = VISION
        for key in events.MULTI_UNIT_CARDS:
            self.assertTrue(F.is_formation(key), key)
            self.assertGreater(F.body_count(F.spawn_spec(key)), 1, key)

    def test_body_counts_are_the_real_games(self):
        """real_game_stats.json wiki_cards_table count (tournament level 11)."""
        path = os.path.join(_SRC, "crsim", "data", "real_game", "real_game_stats.json")
        with open(path, encoding="utf-8") as stream:
            real = json.load(stream)["cards"]
        for key, name in (("skeleton-army", "Skeleton Army"), ("royal-recruits", "Royal Recruits"),
                          ("minion-horde", "Minion Horde"), ("barbarians", "Barbarians"),
                          ("minions", "Minions"), ("skeletons", "Skeletons"),
                          ("goblins", "Goblins"), ("bats", "Bats"), ("royal-hogs", "Royal Hogs"),
                          ("three-musketeers", "Three Musketeers"), ("guards", "Guards")):
            count = real[name].get("wiki_cards_table", {}).get("count")
            count = count.get("value") if isinstance(count, dict) else count
            if count is None:
                continue
            self.assertEqual(F.body_count(F.spawn_spec(key)), int(count), key)

    def test_single_bodies_and_spells_are_not_formations(self):
        for card in ("knight", "hog-rider", "ice-spirit", "fireball", "the-log", "zap",
                     "Knight", "FireballSpell", "LogProjectileRolling", "cannon"):
            self.assertFalse(F.is_formation(card), card)

    def test_a_skeleton_army_play_places_fifteen_deploying_skeletons(self):
        bridge = B.Bridge()
        ids = F.inject_play(bridge, 1, "skeleton-army", 9000, 20000)
        units = [u for u in bridge.snapshot()["units"]]
        self.assertEqual(len(ids), 15)
        self.assertEqual(len(units), 15)
        self.assertTrue(all(u["team"] == 1 and u["row"] == "Skeleton" for u in units))
        self.assertEqual(len({(u["x"], u["y"]) for u in units}), 15 - 2)  # spiral: index 0, 7, 14 on the point

    def test_a_re_seen_play_updates_its_bodies_instead_of_doubling(self):
        bridge = B.Bridge()
        first = F.inject_play(bridge, 1, "minion-horde", 9000, 20000)
        bridge.step(2)
        again = F.inject_play(bridge, 1, "minion-horde", 9000, 20000, deploy_ticks=2)
        self.assertEqual(sorted(first), sorted(again))
        self.assertEqual(len(bridge.snapshot()["units"]), 6)

    def test_the_stagger_is_spent_before_the_deploy(self):
        """Minions have a 100 ms spawn delay: body k waits k*100 ms first."""
        bridge = B.Bridge()
        ids = F.inject_play(bridge, 0, "minions", 9000, 8000)
        units = {u.id: u for u in bridge.battle.units}
        waits = [units[i].wait_countdown for i in ids]
        self.assertEqual(waits[0], 0)
        self.assertTrue(all(w > 0 for w in waits[1:]), waits)
        late = B.Bridge()
        ids = F.inject_play(late, 0, "minions", 9000, 8000, deploy_ticks=40)
        units = {u.id: u for u in late.battle.units}
        self.assertTrue(all(units[i].wait_countdown == 0 for i in ids))
        self.assertTrue(all(units[i].deploy_countdown == 0 for i in ids))

    def test_a_one_body_play_is_exactly_inject(self):
        plain = B.Bridge()
        plain.inject(0, "Knight", 4000, 8000)
        played = B.Bridge()
        self.assertEqual(len(F.inject_play(played, 0, "knight", 4000, 8000)), 1)
        self.assertEqual(plain.snapshot(), played.snapshot())
        self.assertEqual(F.inject_play(B.Bridge(), 0, "zap", 4000, 9000), [])

    def test_a_projectile_spell_after_its_king_fell_is_cast_safely(self):
        """The fold can diverge until a King dies in-sim (the real game would
        have ended; MATCH_RULES).  That side's later Arrows/Fireball/Log had no
        caster and crashed `Battle.step` on impact ('NoneType' ... 'target').
        The engine keeps the fallen King as its side's caster, so the play is
        cast and lands, through `inject` and through the fold."""
        self.assertTrue(F.needs_caster("arrows"))
        self.assertFalse(F.needs_caster("zap"))
        self.assertFalse(F.needs_caster("knight"))
        for card in ("arrows", "fireball", "the-log", 28000000):
            for place in (B.Bridge.inject, F.inject_play):
                with self.subTest(card=card, place=place.__name__):
                    bridge = B.Bridge()
                    bridge.destroy_tower(0, "king")
                    bridge.step(5)              # the cleanup removes the King
                    self.assertIsNone(bridge.battle.find_king(0))
                    hp = bridge.snapshot()["towers"]["1:left"]["hp"]
                    place(bridge, 0, card, 3500, 25500)
                    bridge.step(200)            # used to raise AttributeError
                    self.assertLess(bridge.snapshot()["towers"]["1:left"]["hp"], hp)

    def test_inject_refusals_are_kept(self):
        for args in ((2, 9000, 8000, 0), (0, float("nan"), 8000, 0),
                     (0, B.ARENA_WIDTH, 8000, 0), (0, 9000, 8000, -1),
                     (0, 9000, 8000, 1.5)):
            with self.assertRaises(ValueError, msg=args):
                F.inject_play(B.Bridge(), args[0], "skeleton-army", args[1], args[2],
                              deploy_ticks=args[3])

    def test_d9_board_cards_and_royal_recruits_inject(self):
        for key in list(A.BOARD_ROWS) + ["royal-recruits", "Royal Recruits"]:
            bridge = B.Bridge()
            self.assertTrue(F.inject_play(bridge, 0, key, 9000, 8000), key)
        bridge = B.Bridge()
        self.assertEqual(len(F.inject_play(bridge, 0, "royal-recruits", 9000, 8000)), 6)
        self.assertEqual({u["row"] for u in bridge.snapshot()["units"]}, {"Recruit"})


# ---------------------------------------------------------------------------
# fold_checks (D10)
# ---------------------------------------------------------------------------

# Every live evolution of a multi-body card (spells_evolved: Skeleton Army's soldiers and
# general, the rest the formation's bodies as their *_EV1 row), and the one-body Goblin
# Giant whose evolved body keeps its two Spear Goblin riders.
EVOLVED_FORMATION_CARDS = ["SkeletonArmy", "RoyalRecruits", "RoyalHogs", "Barbarians", "Bats",
                           "Skeletons", "AngryBarbarians", "Wallbreakers", "MinionHorde"]


def _evolved_play_bodies(card, team, x, y):
    """The bodies `Battle.play_card` makes for an evolved play (slot flag, count at its
    cost), as ``(row, x, y, evolved, attached)`` where each was made."""
    from crsim import evolution as E
    from crsim.match_side import EVOLUTION_SLOT
    deck = [card] + FILLER
    flags = [EVOLUTION_SLOT] + [0] * 7
    battle = Battle(seed=7, decks=[deck, deck], slot_flags=[flags, flags])
    side = battle.sides[team]
    side.elixir = 100000
    side.hand.slots[0] = 0
    side.evolution_counts[0] = E.EVOLVED_SPELLS[card].dark_elixir_cost
    made = []
    register = battle._register

    def spy(unit):
        register(unit)
        made.append((unit, unit.entity.x, unit.entity.y))

    battle._register = spy
    assert battle.play_card(team, card, x, y)
    for _ in range(3):
        battle.step()
    return sorted((u.row, ux, uy, bool(u.evolved), bool(u.entity.attached))
                  for u, ux, uy in made)


def _evolved_fold_bodies(card, team, x, y):
    deck = [card] + FILLER
    bridge = B.Bridge(seed=7, decks=[deck, deck])
    before = {u.id for u in bridge.battle.units}
    bridge.inject_play(team, card, x, y, evolved=True)
    return sorted((u.row, u.entity.x, u.entity.y, bool(u.evolved), bool(u.entity.attached))
                  for u in bridge.battle.units if u.id not in before)


class EvolvedFormationTest(unittest.TestCase):
    """A line with ``evolved: true`` of a multi-body card folds the card's evolved play,
    body for body as ``Battle.play_card`` makes it (docs/CONTRACT.md), not one body."""

    def test_the_evolved_formation_is_play_cards_body_for_body(self):
        for card in EVOLVED_FORMATION_CARDS:
            for team, x, y in POINTS[:3]:
                with self.subTest(card=card, team=team, x=x, y=y):
                    played = _evolved_play_bodies(card, team, x, y)
                    folded = _evolved_fold_bodies(card, team, x, y)
                    self.assertGreater(len(played), 1)
                    self.assertTrue(all(body[3] for body in played))
                    self.assertEqual(folded, played)

    def test_an_evolved_skeleton_army_line_folds_its_soldiers_and_general(self):
        line = {"t": "play", "tick": 5, "team": 1, "card": "skeleton-army",
                "tile": [9000.0, 20000.0], "evolved": True}
        units = B.replay_from_seed([line]).battle.units
        rows = sorted(u.row for u in units if u.side == 1 and u.kind == "troop")
        self.assertEqual(rows, ["SkeletonArmy_EV1_General"] + ["SkeletonArmy_EV1_Soldier"] * 15)
        plain = B.replay_from_seed([dict(line, evolved=False)]).battle.units
        self.assertEqual(sorted(u.row for u in plain if u.side == 1 and u.kind == "troop"),
                         ["Skeleton"] * 15)

    def test_evolved_multi_body_lines_fold_every_body_evolved(self):
        for card, row, count in (("royal-recruits", "Recruit_EV1", 6),
                                 ("barbarians", "Barbarian_EV1", 5), ("bats", "Bat_EV1", 5),
                                 ("skeletons", "Skeleton_EV1", 3),
                                 ("wall-breakers", "Wallbreaker_EV1", 2),
                                 ("minion-horde", "MinionHorde_EV1", 6),
                                 ("royal-hogs", "RoyalHog_EV1", 4)):
            with self.subTest(card=card):
                line = {"t": "play", "tick": 5, "team": 0, "card": card,
                        "tile": [9000.0, 8000.0], "evolved": True}
                units = [u for u in B.replay_from_seed([line]).battle.units
                         if u.side == 0 and u.kind == "troop"]
                self.assertEqual([u.row for u in units], [row] * count)
                self.assertTrue(all(u.evolved for u in units))

    def test_the_evolved_goblin_giant_keeps_its_riders(self):
        # Real game: the evolved Goblin Giant carries its two Spear Goblins
        # (SpearGoblinGiant_EV1 is SpearGoblinGiant, skins blanked).
        played = _evolved_play_bodies("GoblinGiant", 0, 9000, 8000)
        self.assertEqual([(b[0], b[4]) for b in played],
                         [("GoblinGiant_EV1", False), ("SpearGoblinGiant", True),
                          ("SpearGoblinGiant", True)])
        folded = _evolved_fold_bodies("GoblinGiant", 0, 9000, 8000)
        self.assertEqual([(b[0], b[4]) for b in folded], [(b[0], b[4]) for b in played])

    def test_every_evolved_play_can_be_forked(self):
        # The vision fold checkpoints by Bridge.fork (a deep copy): an evolved body
        # holding a module (Evo Skeleton Army's evolution_hooks) refused the copy.
        from crsim import evolution as E
        for card in sorted(E.EVOLVED_SPELLS):
            with self.subTest(card=card):
                bridge = B.Bridge()
                bridge.inject_play(0, card, 9000, 8000, evolved=True)
                bridge.step(20)
                clone = bridge.fork()
                clone.step(5)
                bridge.step(5)
                self.assertEqual(clone.snapshot(), bridge.snapshot())

    def test_an_evolved_line_of_a_card_without_evolution_folds_plain(self):
        line = {"t": "play", "tick": 5, "team": 1, "card": "goblin-gang",
                "tile": [9000.0, 20000.0]}
        plain = B.replay_from_seed([line]).snapshot()
        evolved = B.replay_from_seed([dict(line, evolved=True)]).snapshot()
        self.assertEqual(evolved, plain)


class EvolutionCountFoldTest(unittest.TestCase):
    """``replay_from_seed(slot_flags=...)``: the fold marks evolved plays from the deck
    slot's count (the HUD's cycle counter), without a sprite class."""

    @staticmethod
    def _lines(card, n, team=0, y=8000.0, **extra):
        return [dict({"t": "play", "tick": 10 + 40 * i, "team": team, "card": card,
                      "tile": [3500.0 + 5500.0 * (i % 3), y]}, **extra) for i in range(n)]

    @staticmethod
    def _rows(bridge, team=0):
        return [u.row for u in sorted(bridge.battle.units, key=lambda u: u.id)
                if u.side == team and u.kind == "troop" and not u.entity.attached]

    def test_the_count_marks_every_third_knight_play(self):
        from crsim.match_side import EVOLUTION_SLOT
        deck = ["Knight"] + FILLER[1:] + ["Arrows"]
        flags = [EVOLUTION_SLOT] + [0] * 7
        bridge = B.replay_from_seed(self._lines("knight", 4), decks=[deck, deck],
                                    slot_flags=[flags, None])
        # Knight: 2 cycles, so the third play is the evolved one and the count resets.
        self.assertEqual(self._rows(bridge), ["Knight", "Knight", "Knight_EV1", "Knight"])
        self.assertEqual(bridge.battle.sides[0].evolution_counts[0], 1)
        # No slot flags: the lines alone decide, so nothing evolves.
        plain = B.replay_from_seed(self._lines("knight", 4), decks=[deck, deck])
        self.assertEqual(self._rows(plain), ["Knight"] * 4)
        # The line's own evolved agrees with the count: same fold.
        lines = self._lines("knight", 4)
        lines[2]["evolved"] = True
        lines[0]["evolved"] = False
        again = B.replay_from_seed(lines, decks=[deck, deck], slot_flags=[flags, None])
        self.assertEqual(self._rows(again), self._rows(bridge))

    def test_a_line_that_disagrees_with_the_count_is_refused(self):
        from crsim.match_side import EVOLUTION_SLOT
        deck = ["Knight"] + FILLER[1:] + ["Arrows"]
        flags = [EVOLUTION_SLOT] + [0] * 7
        lines = self._lines("knight", 1, evolved=True)
        with self.assertRaises(ValueError):
            B.replay_from_seed(lines, decks=[deck, deck], slot_flags=[flags, None])
        # A card outside an evolution slot can never be evolved.
        with self.assertRaises(ValueError):
            B.replay_from_seed(self._lines("musketeer", 1, evolved=True),
                               decks=[deck, deck], slot_flags=[flags, None])

    def test_an_evolved_formation_from_the_count(self):
        from crsim import evolution as E
        from crsim.match_side import EVOLUTION_SLOT
        deck = ["SkeletonArmy"] + FILLER
        flags = [EVOLUTION_SLOT] + [0] * 7
        cycles = E.EVOLVED_SPELLS["SkeletonArmy"].dark_elixir_cost
        lines = self._lines("skeleton-army", cycles + 1, team=1, y=24000.0)
        for line, x in zip(lines, (3500.0, 14500.0, 9000.0)):
            line["tile"][0] = x  # apart: no body is the re-seen one of an earlier play
        bridge = B.replay_from_seed(lines, decks=[deck, deck], slot_flags=[None, flags])
        rows = self._rows(bridge, team=1)
        self.assertEqual(rows.count("Skeleton"), 15 * cycles)
        self.assertEqual(rows.count("SkeletonArmy_EV1_Soldier"), 15)
        self.assertEqual(rows.count("SkeletonArmy_EV1_General"), 1)


class ProvenanceTest(unittest.TestCase):

    def test_section_1_1_values_pass_with_their_defaults(self):
        self.assertEqual(C.check_play_provenance({}), ("vision", 1.0))
        for source in C.SOURCES:
            self.assertEqual(C.check_play_provenance({"source": source, "conf": 0})[0], source)
        self.assertEqual(C.check_play_provenance({"confidence": 0.25}), ("vision", 0.25))

    def test_outside_values_are_refused(self):
        for bad in ({"source": "camera"}, {"source": None}, {"conf": 7.0},
                    {"conf": -0.01}, {"confidence": -1.0}, {"conf": float("nan")},
                    {"conf": True}, {"conf": "0.5"}, {"conf": None},
                    # The wire name wins, exactly as events.validate reads it.
                    {"conf": 2.0, "confidence": 0.5}):
            with self.assertRaises(ValueError, msg=bad):
                C.check_play_provenance(bad)
        C.check_play_provenance({"conf": 0.5, "confidence": 9.0})

    @unittest.skipIf(VISION is None, "vision/harness is not in this tree")
    def test_the_check_agrees_with_the_vision_validator(self):
        events = VISION[0]
        base = {"t": "play", "tick": 1, "team": 0, "card": "knight", "tile": [4.0, 8.0]}
        for extra in ({}, {"source": "human"}, {"source": "camera"}, {"conf": 0.0},
                      {"conf": 1.0}, {"conf": 1.5}, {"conf": True}, {"confidence": 0.3},
                      {"confidence": -2.0}, {"conf": 0.5, "confidence": 9.0},
                      {"conf": float("nan")}, {"source": ""}):
            line = dict(base, **extra)
            try:
                C.check_play_provenance(line)
                ours = True
            except ValueError:
                ours = False
            self.assertEqual(ours, events.validate(line) == [], extra)


# ---------------------------------------------------------------------------
# The bridge with the hooks applied (D2, D3, D5, D9, D10)
# ---------------------------------------------------------------------------

# vision/tests/test_sim_contract.py TOWERS_AND_UI: detector classes that are
# not card plays.
TOWERS_AND_UI = {"king-tower", "queen-tower", "cannoneer-tower",
                 "dagger-duchess-tower", "clock", "elixir", "drop", "dirt"}


class BridgeContractTest(unittest.TestCase):
    """bridge.py routes the fold through card_aliases / fold_formation /
    fold_checks."""

    def fold(self, lines, **kwargs):
        return B.replay_from_seed(copy.deepcopy(lines), **kwargs)

    def test_d2_the_log_key_and_display_name_deal_the_same_damage(self):
        hp = []
        for card in ("the-log", "The Log", "LogProjectileRolling"):
            snap = self.fold([{"t": "spell", "tick": 10, "team": 0, "card": card,
                               "tile": [3500.0, 20000.0]}, _desync(120)]).snapshot()
            hp.append(snap["towers"]["1:left"]["hp"])
        self.assertEqual(len(set(hp)), 1, hp)
        # 3052 - 35: the shipped rolling row's 268 at -87 % (real game: The Log
        # deals 35 to a crown tower at level 11; was 290 at -80 %, 58).
        self.assertEqual(hp[0], 3017)

    def test_d3_a_multi_unit_play_folds_to_its_formation(self):
        for card, count in (("skeleton-army", 15), ("minion-horde", 6), ("goblin-gang", 6),
                            ("royal-recruits", 6), ("knight", 1)):
            snap = self.fold([{"t": "play", "tick": 5, "team": 1, "card": card,
                               "tile": [9000.0, 20000.0]}]).snapshot()
            self.assertEqual(len(snap["units"]), count, card)
            self.assertTrue(all(u["team"] == 1 for u in snap["units"]))
        log = [{"t": "play", "tick": 5, "team": 1, "card": "skeleton-army",
                "tile": [9000.0, 20000.0]}, _desync(40)]
        digest = [hashlib.sha256(json.dumps(self.fold(log).snapshot(), sort_keys=True)
                                 .encode("utf-8")).hexdigest() for _ in range(2)]
        self.assertEqual(digest[0], digest[1])

    def test_inject_stays_one_body(self):
        """BRIDGE_API 2.1: only inject_play places a formation."""
        bridge = B.Bridge()
        bridge.inject(1, "skeleton-army", 9000, 20000)
        self.assertEqual(len(bridge.snapshot()["units"]), 1)

    def test_d5_every_vision_deck_key_names_its_deck_slot(self):
        for key in VISION_HOG_KEYS + ["Fireball", "The Log", "FireballSpell"]:
            others = [k for k in VISION_HOG_KEYS if not A.same_card(k, key)][:3]
            snap = self.fold([{"tick": 3, "kind": "hand_change", "team": 0,
                               "cards": [key] + others}]).snapshot()
            self.assertEqual(len(snap["hands"][0]), 4, key)
        with self.assertRaises(ValueError):
            self.fold([{"tick": 3, "kind": "hand_change", "team": 0,
                        "cards": ["skeleton-army", "knight", "cannon", "musketeer"]}])

    def test_d10_source_and_confidence_are_checked(self):
        play = {"t": "play", "tick": 10, "team": 0, "card": "knight",
                "tile": [4000.0, 8000.0], "conf": 0.81, "source": "vision"}
        self.fold([play])
        for bad in (dict(play, source="camera"), dict(play, conf=7.0),
                    {"tick": 10, "team": 0, "card_id": 26000000, "tile": (4000, 8000),
                     "confidence": -1.0}):
            with self.assertRaises(ValueError):
                self.fold([bad])

    def test_d9_the_engine_remainder_is_vines_and_rocket_silo(self):
        # Vines left the remainder (2026-12): the shipped Vines row is a spell
        # card_effects plays, so inject("vines") makes it. Rocket Silo stays.
        for key in list(A.BOARD_ROWS) + ["royal-recruits", "vines"]:
            B.Bridge().inject(0, key, 9000, 8000)
        for key in ("rocket-silo",):
            with self.assertRaises((KeyError, ValueError)):
                B.Bridge().inject(0, key, 9000, 8000)

    @unittest.skipIf(VISION is None, "vision/harness is not in this tree")
    def test_d9_remainder_over_the_detector_classes(self):
        """Every mapped detector card folds except rocket-silo (vines folds since
        2026-12), measured as V::BoundaryUnitsTest measures it."""
        _events, spawn, classes = VISION
        failing = set()
        for key in classes:
            card = spawn.card_for_class(key)
            if key in TOWERS_AND_UI or card is None:
                continue
            try:
                B.Bridge().inject(0, card, 9000, 8000)
            except (KeyError, ValueError):
                failing.add(card)
        self.assertEqual(failing, {"rocket-silo"})


# ---------------------------------------------------------------------------
# Card ids (docs/CARD_COMPLETENESS.md, bridge-tools)
# ---------------------------------------------------------------------------

# Display name -> the shipped id (gamedata.json items.spells).
SHIPPED_IDS = {"Goblin Gang": 26000041, "Minion Horde": 26000022,
               "Skeleton Army": 26000012, "Royal Recruits": 26000047,
               "The Log": 28000011, "the-log": 28000011, "Skeletons": 26000010,
               "Knight": 26000000, "Fireball": 28000000}


class CardIdTest(unittest.TestCase):

    def test_a_display_name_maps_to_its_shipped_card_id(self):
        """card_id(display) used to resolve the body row first: Goblin Gang ->
        Goblin -> Goblins' 26000002, and The Log had no id at all."""
        for card, cid in SHIPPED_IDS.items():
            self.assertEqual(B.card_id(card), cid, card)
            self.assertEqual(B.card_id(B.card_name(cid)), cid, card)

    def test_the_default_deck_rows_keep_their_ids(self):
        for row, cid in (("Skeleton", 26000010), ("HogRider", 26000021),
                         ("IceSpirits", 26000030), ("Goblin", 26000002)):
            self.assertEqual(B.card_id(row), cid, row)
        # A stats row keeps its own answer: the projectile rows stay id-less
        # (test_crown_shares_all.DuplicateRowTest).
        for row in ("FireballSpell", "LogProjectileRolling"):
            with self.assertRaises(KeyError):
                B.card_id(row)

    def test_a_formation_body_shows_its_cards_id_in_the_snapshot(self):
        """A played Skeleton Army's bodies showed the Skeleton body's id."""
        for card, cid in (("SkeletonArmy", 26000012), ("GoblinGang", 26000041),
                          ("MinionHorde", 26000022), ("RoyalRecruits", 26000047)):
            with self.subTest(card=card):
                deck = [card] + FILLER
                # Plays on tick 0: opt out of the start lock (MATCH_RULES M8).
                bridge = B.Bridge(decks=[deck, deck], start_cooldown=False)
                battle = bridge.battle
                battle.sides[0].elixir = 100000
                battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
                self.assertTrue(battle.play_card(0, card, 9000, 8000))
                bridge.step(5)
                ids = {u["card_id"] for u in bridge.snapshot()["units"] if u["team"] == 0}
                self.assertEqual(ids, {cid})

    def test_a_folded_formation_shows_its_cards_id(self):
        snap = B.replay_from_seed([{"t": "play", "tick": 5, "team": 1,
                                    "card": "skeleton-army",
                                    "tile": [9000.0, 20000.0]}]).snapshot()
        self.assertEqual({u["card_id"] for u in snap["units"]}, {26000012})
        snap = B.replay_from_seed([{"t": "play", "tick": 5, "team": 1, "card": "knight",
                                    "tile": [9000.0, 20000.0]}]).snapshot()
        self.assertEqual({u["card_id"] for u in snap["units"]}, {26000000})

def tearDownModule():
    # Rows evolution modules added to the shared tables (evolved bodies): whole-table
    # pins must not see them.
    from crsim.evolution import remove_runtime_rows
    remove_runtime_rows()


if __name__ == "__main__":
    unittest.main(verbosity=2)
