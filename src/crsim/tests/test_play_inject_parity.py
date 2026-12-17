# Audit: does the body `Battle.play_card` creates agree with the body
# `Bridge.inject` creates, for every card the shipped client can play?
#
# The pinned measurements below were taken at the tile centre
# (9500, 10500) on side 0 and at (9500, 22500) on side 1.  (Were (9000, 10000)
# and (9000, 22000): `play_card` now places through deploy_mask, crforge's
# CardPlacement.place, which snaps a play to its tile centre while `inject`
# keeps the raw point, so the audit aims at the tile centre both paths share.)  The
# per-card-level and `kind` gaps found by the audit are fixed (level lookup and
# the observation `level` field in `bridge.py`/`battle.py`; `kind` in
# `Battle._spawn`) and re-pinned here; everything else remains a measurement.
#
# The "playable" universe is the 146 rows in the shipped `crsim/data/legacy/gamedata.json`
# `items.spells` table.  Nine of them `play_card` refuses (four rows have no
# stats, four are tower-set pseudo-cards, and Mirror is not playable); the
# remaining 137 are the cards the vision stack can fold.  Two curated deck rows
# (`FireballSpell`, `LogProjectileRolling`) are not gamedata cards but are
# playable by `play_card`, so the spell audit includes them separately.
#
# How the two paths differ, measured (see the tests for the pins):
#
#   * `inject` places exactly one body, at the command point.  `play_card`
#     queues the card's whole formation: 22 cards make 2-15 bodies, offset on
#     the published ring, and are all created on the first `step()` after the
#     call, not by the call itself.
#   * `play_card` is therefore first *observed* one tick (50 ms) after the
#     call.  Against an as-created `inject` its deploy timer is 50 ms shorter
#     (Miner, underground, is 0 both ways) and no HP has been lost to decay
#     yet (pinned empty).  At equal ticks those differences vanish.
#   * identity: a `PlayEvent` carries a numeric card id and the fold injects
#     by id.  `inject(id)` names the body after the gamedata card row, while
#     `play_card` names it after the formation child.  The two labels differ
#     for 21 body cards; the `row` (the stats row) agrees everywhere.  The
#     name/display-name path (`inject("GoblinHut")`) resolves through
#     `resolve_card_row` and has four different single-card labels.
#   * Miner is a tunneller: `play_card` first sees it at its own King in
#     SPAWN_PATHFIND, not at the command point, while `inject` puts the body on
#     the command point in DEPLOYING.
#   * Tesla has an even (2-tile) footprint: the deploy mask snaps such a
#     building to the tile corner (PlacementSearch.snap), so `play_card` puts
#     it on (9000, 10000) while `inject` keeps the command point.
#   * per-card levels reach `Battle` through `card_levels=({gamedata name:
#     level}, ...)` (see `crsim.scenario_levels.card_levels`).  The lookup tries
#     the caller's spelling, its resolved row and an alias spelling before the
#     side default, so `play_card("GoblinHut")`, `inject("GoblinHut")` and
#     `inject(id)` all read the table entry.  `observation()` publishes the
#     body's `level` alongside `hp`/`max`.
#   * a body's `kind` follows its row's `is_building`, so `play_card` and
#     `inject` agree on the label as well as on `entity.building`.

import os
import sys
import unittest
from functools import lru_cache

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim import riders
from crsim import state as S
from crsim.battle import Battle, TICK_MS, Unit
from crsim.card_data_all import CARDS as ALL_CARDS
from crsim.card_data_all import resolve as resolve_card_row

TILE_X, TILE_Y = 9500, 10500
SIDE1_Y = 22500

# The rows `play_card` refuses.  Three resolve to rows with no stats at all
# (SuperKnight, SkeletonWarriors_SpookyChess, GoblinRocketSilo); four are the
# client's tower-set pseudo-cards. TriWizards left 2026-12: Wizard Trio deploys
# the shipped CHARACTER.TriWizard plus an Electro and an Ice Wizard.
# Re-pinned 2026-12 (new-cards hooks in battle.py): the NotVisible event cards
# (Wizard Trio, Warmth, Party Rocket; card_effects.EVENT_ONLY_ROWS) are refused
# on the ladder before anything is spent; an event battle still plays them
# (test_card_effects.EventOnlyTest).
UNACCEPTED = (
    "SuperKnight",
    "SkeletonWarriors_SpookyChess",
    "GoblinRocketSilo",
    "TriWizards",
    "WarmSpell",
    "GoblinPartyRocket",
    "Mirror",
    "King_PrincessTowers",
    "King_CannonTowers",
    "King_KnifeTowers",
    "King_ChefTowers",
)

# The curated deck rows that are not gamedata cards but are played as spells.
CURATED_SPELLS = ("FireballSpell", "LogProjectileRolling")

# card -> number of bodies play_card creates.  Every other body card makes one.
MULTI_SPAWN = {
    "Archer": 2,
    "Goblins": 4,
    "Minions": 3,
    "Barbarians": 5,
    "Skeletons": 3,
    "SkeletonArmy": 15,
    "SpearGoblins": 3,
    "MinionHorde": 6,
    "SkeletonWarriors": 3,
    "ThreeMusketeers": 3,
    "GoblinGang": 6,
    "AngryBarbarians": 2,
    "RoyalRecruits": 6,
    "Bats": 5,
    "MiniSparkys": 3,
    "Rascals": 3,
    "Wallbreakers": 2,
    "RoyalHogs": 4,
    "SuperArcher": 2,
    "RoyalRecruits_Chess": 8,
    "SkeletonDragons": 2,
    "Goblinstein": 2,
}

# body card -> (label play_card gives the first body, label inject(id) gives it).
# The row (stats identity) agrees; only the card label differs.
INJECT_ID_CARD_DIFFS = {
    "Goblins": ("Goblin", "Goblins"),
    "Minions": ("Minion", "Minions"),
    "Barbarians": ("Barbarian", "Barbarians"),
    "Skeletons": ("Skeleton", "Skeletons"),
    "SkeletonArmy": ("Skeleton", "SkeletonArmy"),
    "SpearGoblins": ("SpearGoblin", "SpearGoblins"),
    "MinionHorde": ("Minion", "MinionHorde"),
    "SkeletonWarriors": ("SkeletonWarrior", "SkeletonWarriors"),
    # 2026-12: the reworked row (real game > the 2023 catalogue).
    "ThreeMusketeers": ("ThreeMusketeer_Rework", "ThreeMusketeers"),
    "GoblinGang": ("Goblin", "GoblinGang"),
    "AngryBarbarians": ("AngryBarbarian", "AngryBarbarians"),
    "RoyalRecruits": ("Recruit", "RoyalRecruits"),
    "Bats": ("Bat", "Bats"),
    "MiniSparkys": ("MiniZapMachine", "MiniSparkys"),
    "Rascals": ("RascalBoy", "Rascals"),
    "Wallbreakers": ("Wallbreaker", "Wallbreakers"),
    "RoyalHogs": ("RoyalHog", "RoyalHogs"),
    "RoyalRecruits_Chess": ("Recruit_Chess", "RoyalRecruits_Chess"),
    "SkeletonDragons": ("SkeletonDragon", "SkeletonDragons"),
    "ElixirGolem": ("ElixirGolem1", "ElixirGolem"),
    "SuperHogRiderTerry": ("SuperHogRider_Terry", "SuperHogRiderTerry"),
    # 2026-12-01 (heal-spirit): the "Heal" card (28000016) plays the HealSpirit
    # troop; inject(id) keeps the card's own name, as for ElixirGolem.
    "Heal": ("HealSpirit", "Heal"),
    # 2026-12 (new-cards hooks): a Spirit Empress play labels its body by the
    # option row it takes (card_effects._play_spirit_empress); inject(id) keeps
    # the card name. Was a by-name difference ("MergeMaiden" vs the row).
    # TriWizards left: an event card the ladder refuses (card_effects).
    "MergeMaiden": ("MergeMaiden_Normal", "MergeMaiden"),
}

# body card -> (play_card label, inject(name) label).  The name path resolves
# through resolve_card_row, so these single-row aliases are named differently
# from play_card's body; the row still agrees.
INJECT_NAME_CARD_DIFFS = {
    "RamRider": ("RamRider", "Ram"),
    "GoblinHut": ("GoblinHut", "GoblinHut_Rework"),
    "Elixir Collector": ("Elixir Collector", "ElixirCollector"),
    # MergeMaiden moved to the by-id list with the new-cards hooks; Heal (the
    # Heal Spirit) is by id too (main's heal-spirit).
    # 2026-12: the client key FirespiritHut resolves to the reworked Furnace
    # troop (REWORKED_ROWS); it used to reach the retired 2023 building row.
    "FirespiritHut": ("FirespiritHut", "Furnace_rework"),
}

# Variant cards: play_card picks the option by the side's elixir
# (card_effects.spirit_empress_option: MergeMaiden_Mounted at 6+, else
# MergeMaiden_Normal), inject(id) always places the card's row. The parity
# measurements play them at this elixir, the ground option inject makes; the
# air option is pinned in test_card_effects.SpiritEmpressTest.
VARIANT_ELIXIR = {"MergeMaiden": 5}

# The tunnellers: play_card moves the body to its own King for the underground
# leg; inject leaves it on the command point.  The Goblin Drill card makes its
# GoblinDrillDig, which tunnels like the Miner and morphs into the GoblinDrill
# building on arrival (real game; crforge CharacterSpawns.morph).
UNDERGROUND = ("Miner", "GoblinDrill")

# Tunnellers whose arrival morphs the dig into a building: inject puts what the
# camera sees on the tile, the surfaced building (Unit.surface_in_place ->
# Battle._morph_on_arrival), while play_card's body is still the dig.  card ->
# the row inject makes.  Its row, stats, label and kind differ by design.
SURFACES_MORPHED = {"GoblinDrill": "GoblinDrill"}

# Even-footprint buildings the deploy mask snaps to the tile corner on the play
# path; inject keeps the command point.  card -> play_card's point.
CORNER_SNAPPED = {"Tesla": (9000, 10000)}

# The placed building cards (plus the resolved rows the engine creates) that
# must carry `kind="building"`, `entity.building` and `config.is_building`.
# Cannon, FirespiritHut and GoblinDrill's resolved row do not yet carry the
# generated `is_building` column; `Battle._spawn`'s membership fallback keeps
# them buildings while the data lands.
PLACED_BUILDINGS = frozenset((
    # GoblinDrill left this list: its card makes the tunnelling dig, a
    # character; the building appears only when the dig surfaces.
    # FirespiritHut left it too (2026-12, shipped tables): the client key plays
    # the reworked Furnace, a troop (REWORKED_ROWS; real game since the rework).
    "Cannon",
    "Tesla", "Xbow", "Mortar", "InfernoTower", "BombTower",
    "BarbarianHut", "GoblinHut", "GoblinHut_Rework", "GoblinPartyHut",
    "GoblinCage", "Elixir Collector", "ElixirCollector",
    "BarbarianLauncher", "Tombstone",
))

# single-body card -> (HP play_card shows after its creation tick,
#                       HP inject shows as created).  Measured empty at this
#                       commit: the first tick's lifetime decay does not move a
#                       body's HP before it is observed.  Any card that starts
#                       losing HP on that tick shows up as a difference here.
LIFETIME_HP_LOSS_AT_FIRST_TICK = {}

# `Battle._spawn` now derives `kind` from the row's `is_building`, so both
# paths label a building "building" and everything else "troop"; the body's
# `entity.building` flag agrees with that label.


def _card_tables():
    """(names, name -> id) from the shipped client table."""
    B._load_card_ids()
    ids = {name: cid for cid, name in B._CARD_NAMES_BY_ID.items()}
    return tuple(sorted(ids)), ids


SHIPPED_CARDS, CARD_IDS = _card_tables()
PLAYABLE = tuple(name for name in SHIPPED_CARDS if name not in UNACCEPTED)


def _view(unit):
    return {
        "id": unit.id,
        "card": unit.card,
        "row": unit.row,
        "x": unit.entity.x,
        "y": unit.entity.y,
        "level": unit.level,
        "hp": unit.hp.hit_points if unit.hp else None,
        "max": unit.hp.maximum if unit.hp else None,
        "state": unit.entity.state,
        "deploy": unit.deploy_countdown,
        "wait": unit.wait_countdown,
        "kind": unit.kind,
        "side": unit.side,
        "attached": unit.entity.attached,
    }


def _bodies(bridge, before):
    # An attached rider (riders.py: Goblin Giant's Spear Goblins, the Ram's
    # rider) rides its parent and is not a body: both paths make it (play_card
    # before the parent, inject after it, on the parent's ring), and the bridge
    # publishes it with attached=True. The parity here is about bodies.
    return [_view(unit) for unit in bridge.battle.units
            if unit.id not in before and unit.kind not in ("king", "princess")
            and not unit.entity.attached]


def _pending(battle):
    """The queued spawns/spells as (row, x, y, level, wait) / (row, x, y)."""
    spawns = tuple((entry[2], int(entry[3]), int(entry[4]), int(entry[5]),
                    int(entry[6]) if len(entry) > 6 else 0)
                   for entry in battle.pending_spawns)
    spells = tuple((entry[2], int(entry[3]), int(entry[4]))
                   for entry in battle.pending_spells)
    return spawns, spells


def _side_case(card):
    """play_card vs inject on side 1 at (TILE_X, SIDE1_Y)."""
    battle = Battle(decks=(("Knight",) * 8, (card,) * 8), levels=(11, 11))
    battle.sides[1].elixir = VARIANT_ELIXIR.get(card, 10) * 10000
    battle.sides[1].hand.slots[0] = battle._deck_index(1, card)
    before = {unit.id for unit in battle.units}
    accepted = battle.play_card(1, card, TILE_X, SIDE1_Y)
    if accepted:
        battle.step()
    played = [_view(unit) for unit in battle.units
              if unit.id not in before and not unit.entity.attached]
    bridge = B.Bridge()
    base = {unit.id for unit in bridge.battle.units}
    bridge.inject(1, CARD_IDS[card], TILE_X, SIDE1_Y)
    bridge.step()
    injected = _bodies(bridge, base)
    return played, injected


@lru_cache(maxsize=None)
def measure(card):
    """play_card, inject(id) and inject(name) for one card at (TILE_X, TILE_Y)."""
    decks = ((card,) * 8, ("Knight",) * 8)
    # play_card on tick 0: opt out of the battle-start lock (MATCH_RULES M8).
    played_bridge = B.Bridge(decks=decks, start_cooldown=False)
    played_bridge.battle.sides[0].elixir = VARIANT_ELIXIR.get(card, 10) * 10000
    played_bridge.battle.sides[0].hand.slots[0] = (
        played_bridge.battle._deck_index(0, card))
    before = {unit.id for unit in played_bridge.battle.units}
    accepted = played_bridge.battle.play_card(0, card, TILE_X, TILE_Y)
    result = {"card": card, "accepted": accepted}
    if not accepted:
        return result
    result["play_pending"] = _pending(played_bridge.battle)
    result["play_pre"] = _bodies(played_bridge, before)
    result["play_error"] = None
    try:
        played_bridge.step()
    except Exception as error:  # pragma: no cover - pinned by the universe test
        result["play_error"] = "%s: %s" % (type(error).__name__, error)
        result["play"] = []
        result["play_obs"] = None
    else:
        result["play"] = _bodies(played_bridge, before)
        result["play_obs"] = played_bridge.observation()

    for key, argument in (("id", CARD_IDS[card]), ("name", card)):
        bridge = B.Bridge()
        base = {unit.id for unit in bridge.battle.units}
        try:
            uid = bridge.inject(0, argument, TILE_X, TILE_Y)
        except Exception as error:
            result[key + "_error"] = "%s: %s" % (type(error).__name__, error)
            continue
        result[key + "_uid"] = uid
        result[key + "_pending"] = _pending(bridge.battle)
        result[key + "_pre"] = _bodies(bridge, base)
        if key == "id":
            try:
                bridge.step()
            except Exception as error:  # pragma: no cover
                result[key + "_step_error"] = "%s: %s" % (type(error).__name__, error)
                result[key + "_post"] = []
                result[key + "_obs"] = None
            else:
                result[key + "_post"] = _bodies(bridge, base)
                result[key + "_obs"] = bridge.observation()
        else:
            try:
                bridge.step()
            except Exception as error:  # pragma: no cover
                result[key + "_step_error"] = "%s: %s" % (type(error).__name__, error)
                result[key + "_post"] = []
            else:
                result[key + "_post"] = _bodies(bridge, base)
    return result


def body_cards():
    return tuple(card for card in PLAYABLE
                 if measure(card).get("play"))


def injected_body(measured, key="id"):
    """The one body an inject path made (as created, else after one step)."""
    return (measured.get(key + "_pre") or measured.get(key + "_post"))[0]


def single_body_cards():
    return tuple(card for card in PLAYABLE if len(measure(card).get("play") or ()) == 1)


def spell_cards():
    return tuple(card for card in PLAYABLE
                 if measure(card).get("accepted")
                 and not measure(card)["play"]
                 and any(measure(card)["play_pending"]))


class UniverseTest(unittest.TestCase):
    """The measured card universe; a change here is a change in what is playable."""

    def test_the_shipped_table_is_146_cards_and_135_play(self):
        self.assertEqual(len(SHIPPED_CARDS), 146)
        # 137 + TriWizards (2026-12), less the three event cards the ladder
        # refuses (TriWizards, WarmSpell, GoblinPartyRocket; new-cards hooks).
        self.assertEqual(len(PLAYABLE), 135)
        self.assertEqual(set(c for c in SHIPPED_CARDS if c not in PLAYABLE),
                         set(UNACCEPTED))

    def test_play_card_accepts_exactly_the_pinned_universe(self):
        for card in SHIPPED_CARDS:
            with self.subTest(card=card):
                self.assertEqual(measure(card)["accepted"], card in PLAYABLE)
                if card in PLAYABLE:
                    # The current engine steps every accepted play without a
                    # crash.  (Transient sibling edits have broken this before;
                    # pinning it makes the regression loud.)
                    self.assertIsNone(measure(card)["play_error"], card)

    def test_the_pinned_buckets_cover_the_playable_cards_once(self):
        bodies = set(body_cards())
        spells = set(spell_cards())
        self.assertEqual(bodies & spells, set())
        self.assertEqual(bodies | spells, set(PLAYABLE))
        self.assertEqual({c for c in bodies if len(measure(c)["play"]) > 1},
                         set(MULTI_SPAWN))
        self.assertEqual(len(single_body_cards()) + len(MULTI_SPAWN), len(bodies))


class EqualTickBodyParityTest(unittest.TestCase):
    """At the same tick, inject(id) makes the body play_card makes."""

    def test_every_body_card_agrees_on_side_row_level_hp_and_deploy_state(self):
        for card in body_cards():
            with self.subTest(card=card):
                played = measure(card)["play"]
                injected = measure(card)["id_post"]
                self.assertEqual(len(injected), 1)
                self.assertEqual(played[0]["side"], injected[0]["side"])
                self.assertEqual(played[0]["level"], injected[0]["level"])
                if card in SURFACES_MORPHED:
                    self.assertEqual(injected[0]["row"], SURFACES_MORPHED[card])
                    continue
                self.assertEqual(played[0]["row"], injected[0]["row"])
                self.assertEqual(played[0]["hp"], injected[0]["hp"])
                self.assertEqual(played[0]["max"], injected[0]["max"])
                if card not in UNDERGROUND:
                    self.assertEqual(played[0]["state"], injected[0]["state"])
                    self.assertEqual(played[0]["deploy"], injected[0]["deploy"])
                self.assertEqual(played[0]["wait"], injected[0]["wait"])

    def test_tunnellers_start_underground_on_the_play_path(self):
        for card in UNDERGROUND:
            with self.subTest(card=card):
                played = measure(card)["play"][0]
                injected = measure(card)["id_post"][0]
                self.assertEqual(played["state"], S.SPAWN_PATHFIND)
                self.assertEqual(played["deploy"], 0)
                self.assertEqual(injected["state"], S.DEPLOYING)

    def test_every_single_body_card_matches_in_every_compared_field(self):
        for card in single_body_cards():
            with self.subTest(card=card):
                played = measure(card)["play"][0]
                injected = measure(card)["id_post"][0]
                differences = {key for key in played if played[key] != injected[key]}
                expected = set()
                if card in INJECT_ID_CARD_DIFFS:
                    expected.add("card")
                if card in UNDERGROUND:
                    expected.update(("x", "y", "state", "deploy"))
                if card in SURFACES_MORPHED:
                    # The building is made after the dig, so it has the next id.
                    expected.update(("id", "row", "kind", "hp", "max"))
                if card in CORNER_SNAPPED:
                    expected.update(("x", "y"))
                if riders.rider_spec(played["row"]) is not None:
                    # Added 2026-12-01 (riders): play_card makes the riders
                    # before the parent (lower ids, crforge attachRiders in a
                    # card play); inject makes them after it. Only the id moves.
                    expected.add("id")
                row = resolve_card_row(played["row"])
                data = ALL_CARDS.get(row) or {}
                if (card not in SURFACES_MORPHED and not data.get("is_building")
                        and (row in PLACED_BUILDINGS or card in PLACED_BUILDINGS)):
                    # The play path's membership fallback makes this a
                    # building; inject still reads only the row column, which
                    # the data tables are still being filled in.
                    expected.add("kind")
                self.assertEqual(differences, expected)

    def test_multi_spawn_cards_inject_one_body_matching_the_first_child(self):
        for card, count in MULTI_SPAWN.items():
            with self.subTest(card=card):
                measured = measure(card)
                played = measured["play"]
                injected = measured["id_post"]
                self.assertEqual(len(played), count)
                self.assertEqual(len(injected), 1)
                self.assertEqual((injected[0]["x"], injected[0]["y"]),
                                 (TILE_X, TILE_Y))
                # The injected body is the formation's first child: same stats
                # row, level, HP, deploy state; only its card label can differ.
                self.assertEqual(injected[0]["row"], played[0]["row"])
                self.assertEqual(injected[0]["level"], played[0]["level"])
                self.assertEqual(injected[0]["hp"], played[0]["hp"])
                self.assertEqual(injected[0]["state"], played[0]["state"])
                self.assertEqual(injected[0]["deploy"], played[0]["deploy"])
                self.assertNotEqual((played[0]["x"], played[0]["y"]),
                                    (TILE_X, TILE_Y))

    def test_both_sides_are_reported_identically(self):
        for card in body_cards():
            with self.subTest(card=card):
                played, injected = _side_case(card)
                self.assertEqual(len(injected), 1)
                self.assertEqual(played[0]["side"], 1)
                self.assertEqual(injected[0]["side"], 1)
                self.assertEqual(played[0]["level"], injected[0]["level"])
                if card in SURFACES_MORPHED:
                    self.assertEqual(injected[0]["row"], SURFACES_MORPHED[card])
                    continue
                self.assertEqual(played[0]["row"], injected[0]["row"])
                self.assertEqual(played[0]["hp"], injected[0]["hp"])


class InjectionTileInvariantTest(unittest.TestCase):
    """§2.1: the injected body is on the command point, one body per event."""

    def test_every_injected_body_is_exactly_on_the_command_tile(self):
        checked = 0
        for card in body_cards():
            with self.subTest(card=card):
                injected = measure(card)["id_pre"]
                self.assertEqual(len(injected), 1)
                self.assertEqual((injected[0]["x"], injected[0]["y"]),
                                 (TILE_X, TILE_Y))
                checked += 1
        self.assertEqual(checked, len(body_cards()))

    def test_inject_returns_the_id_of_that_exact_body(self):
        for card in body_cards():
            with self.subTest(card=card):
                measured = measure(card)
                self.assertIsNotNone(measured["id_uid"])
                self.assertEqual(measured["id_uid"], measured["id_pre"][0]["id"])

    def test_tunnellers_are_the_only_bodies_play_card_moves_off_the_tile(self):
        moved = {}
        for card in single_body_cards():
            body = measure(card)["play"][0]
            if (body["x"], body["y"]) != (TILE_X, TILE_Y):
                moved[card] = (body["x"], body["y"])
        self.assertEqual(set(moved), set(UNDERGROUND) | set(CORNER_SNAPPED))
        self.assertLess(moved["Miner"][1], TILE_Y)
        for card, point in CORNER_SNAPPED.items():
            self.assertEqual(moved[card], point, card)


class SpellInjectionTest(unittest.TestCase):
    """A spell queues an effect and has no body on either path."""

    def test_every_spell_injects_without_a_body_and_queues_the_same_effect(self):
        spells = spell_cards()
        # 23 since 2026-12: Heal (Heal Spirit) and MergeMaiden (Spirit
        # Empress) deploy troops now. 21 since the new-cards hooks: Warmth and
        # Party Rocket are event cards the ladder refuses.
        self.assertEqual(len(spells), 21)
        for card in spells:
            with self.subTest(card=card):
                measured = measure(card)
                self.assertEqual(measured["play"], [])
                self.assertTrue(any(measured["play_pending"]))
                self.assertIsNone(measured["id_uid"])
                self.assertEqual(measured["id_pre"], [])
                self.assertEqual(measured["id_pending"], measured["play_pending"])
                # The name path now keeps a SPELL_CARDS row as itself (Rage/
                # Heal no longer resolve to a bottle/spirit body).
                self.assertIsNone(measured["name_uid"])
                self.assertEqual(measured["name_pre"], [])
                self.assertEqual(measured["name_pending"], measured["play_pending"])

    def test_curated_projectile_spell_rows_queue_the_same_effect(self):
        for card in CURATED_SPELLS:
            with self.subTest(card=card):
                battle = Battle(decks=((card,) * 8, ("Knight",) * 8), levels=(11, 11))
                battle.sides[0].elixir = 100000
                battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
                before = {unit.id for unit in battle.units}
                self.assertTrue(battle.play_card(0, card, TILE_X, TILE_Y))
                queued = _pending(battle)
                battle.step()
                self.assertEqual([u for u in battle.units if u.id not in before], [])

                bridge = B.Bridge()
                base = {unit.id for unit in bridge.battle.units}
                self.assertIsNone(bridge.inject(0, card, TILE_X, TILE_Y))
                self.assertEqual(_pending(bridge.battle), queued)
                self.assertEqual(_bodies(bridge, base), [])

    def test_the_25_spells_are_exactly_play_card_s_non_body_rows(self):
        self.assertEqual(set(spell_cards()),
                         set(PLAYABLE) - set(body_cards()))


class LevelIdentityTest(unittest.TestCase):
    """How per-card levels are conveyed, and what the bridge currently does.

    `scenario_levels.card_levels` returns ``({gamedata name: absolute level}, ...)``
    and the stack is expected to pass it as ``Bridge(card_levels=...)`` /
    ``Battle(card_levels=...)``.  Lookup is by the exact string the caller used,
    so the numeric-id path (which `replay_from_seed` prefers) hits, while an
    alias spelling misses and falls back to the side default.
    """

    def test_play_at_a_card_level_differs_from_default_inject(self):
        levels = ({"Knight": 5}, {})
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8),
                        levels=(11, 11), card_levels=levels)
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Knight")
        before = {unit.id for unit in battle.units}
        self.assertTrue(battle.play_card(0, "Knight", TILE_X, TILE_Y))
        battle.step()
        played = [unit for unit in battle.units if unit.id not in before][0]
        self.assertEqual((played.level, played.hp.maximum), (5, 1007))

        default = B.Bridge()
        default.inject(0, "Knight", TILE_X, TILE_Y)
        unit = [u for u in default.battle.units if u.card == "Knight"][0]
        self.assertEqual((unit.level, unit.hp.maximum), (11, 1766))

    def test_every_spelling_honours_card_levels(self):
        levels = ({"GoblinHut": 5, "Knight": 5}, {})
        for label, argument in (("name", "GoblinHut"),
                                ("id", CARD_IDS["GoblinHut"]),
                                ("resolved", "GoblinHut_Rework")):
            with self.subTest(argument=label):
                bridge = B.Bridge(levels=(11, 11), card_levels=levels)
                bridge.inject(0, argument, TILE_X, TILE_Y)
                hut = [u for u in bridge.battle.units
                       if u.row == "GoblinHut_Rework"][0]
                self.assertEqual((hut.level, hut.hp.maximum), (5, 673))

        # play_card shows the same answer for the gamedata spelling, the
        # display alias and the resolved-row spelling.
        for spelling in ("GoblinHut", "Goblin Hut", "GoblinHut_Rework"):
            with self.subTest(spelling=spelling):
                battle = Battle(decks=(("GoblinHut",) * 8, ("Knight",) * 8),
                                levels=(11, 11), card_levels=levels)
                battle.sides[0].elixir = 100000
                battle.sides[0].hand.slots[0] = battle._deck_index(0, "GoblinHut")
                before = {unit.id for unit in battle.units}
                self.assertTrue(battle.play_card(0, spelling, TILE_X, TILE_Y))
                battle.step()
                unit = [u for u in battle.units if u.id not in before][0]
                self.assertEqual((unit.level, unit.hp.maximum), (5, 673), spelling)

    def test_observation_publishes_level(self):
        levels = ({"GoblinHut": 5}, {})
        bridge = B.Bridge(levels=(11, 11), card_levels=levels)
        bridge.inject(0, "GoblinHut", TILE_X, TILE_Y)
        row = [u for u in bridge.observation()["units"]
               if u["row"] == "GoblinHut_Rework"][0]
        self.assertEqual(set(row), B.UNIT_KEYS)
        self.assertIn("level", row)
        self.assertEqual(row["level"], 5)
        self.assertEqual(row["max"], 673)


class ObservationRoundTripTest(unittest.TestCase):
    """What the vision stack reads after each path is what the body holds."""

    @staticmethod
    def expected(view, played=None):
        maximum = view["max"]
        return {
            "unit_id": view["id"],
            # A played body names the card it was played from (Unit.played_card,
            # 2026-12-01: Skeleton Army's Skeletons show 26000012, not the
            # Skeleton body's 26000010); its own row's id when that card has none.
            "card_id": B._safe_card_id(played) or B._safe_card_id(view["card"]),
            "card": view["card"],
            "row": view["card"],
            "team": view["side"],
            "side": view["side"],
            "x": view["x"],
            "y": view["y"],
            "position": (view["x"], view["y"]),
            "hp": view["hp"],
            "max": maximum,
            "fraction": (view["hp"] / maximum) if maximum else 0.0,
            "state": view["state"],
            "level": view["level"],
            "attached": view["attached"],
        }

    def check(self, body, observation, played=None):
        row = [unit for unit in observation["units"]
               if unit["unit_id"] == body["id"]]
        self.assertEqual(len(row), 1, body["card"])
        self.assertEqual(row[0], self.expected(body, played))
        self.assertEqual(set(row[0]), B.UNIT_KEYS)

    def test_play_card_bodies_round_trip_through_observation(self):
        for card in body_cards():
            with self.subTest(card=card):
                measured = measure(card)
                self.assertIsNotNone(measured["play_obs"])
                for body in measured["play"]:
                    self.check(body, measured["play_obs"], played=card)

    def test_inject_bodies_round_trip_through_observation(self):
        for card in body_cards():
            with self.subTest(card=card):
                measured = measure(card)
                self.assertIsNotNone(measured["id_obs"])
                for body in measured["id_post"]:
                    self.check(body, measured["id_obs"])

    def test_the_round_trip_keeps_the_row_identity_each_path_created(self):
        """The stack sees play_card's child row and inject(id)'s card row."""
        for card in body_cards():
            with self.subTest(card=card):
                measured = measure(card)
                played = {u["card"] for u in measured["play_obs"]["units"]}
                injected = {u["card"] for u in measured["id_obs"]["units"]}
                self.assertIn(measured["play"][0]["card"], played)
                self.assertIn(measured["id_post"][0]["card"], injected)


class AsCreatedDifferenceTest(unittest.TestCase):
    """The pinned differences between play_card's first observation and an
    as-created inject: one tick of deploy timer and one tick of decay."""

    def test_play_card_makes_its_bodies_on_the_first_step_not_on_the_call(self):
        for card in body_cards():
            with self.subTest(card=card):
                measured = measure(card)
                self.assertEqual(measured["play_pre"], [])
                self.assertTrue(measured["id_pre"])

    def test_deploy_timer_is_one_tick_shorter_on_the_play_path(self):
        for card in body_cards():
            with self.subTest(card=card):
                played = measure(card)["play"][0]
                injected = measure(card)["id_pre"][0]
                if card in UNDERGROUND:
                    # The play path starts the tunneller in SPAWN_PATHFIND at
                    # its own King; inject has no underground leg.
                    self.assertEqual((played["state"], played["deploy"]),
                                     (S.SPAWN_PATHFIND, 0))
                    self.assertEqual(injected["state"], S.DEPLOYING)
                    continue
                self.assertEqual(played["state"], injected["state"])
                self.assertEqual(played["deploy"],
                                 max(0, injected["deploy"] - TICK_MS))

    def test_lifetime_decay_does_not_move_hp_before_the_first_observation(self):
        measured = {}
        for card in single_body_cards():
            if card in SURFACES_MORPHED:
                continue
            played = measure(card)["play"][0]
            injected = measure(card)["id_pre"][0]
            if (played["hp"], played["max"]) != (injected["hp"], injected["max"]):
                measured[card] = (played["hp"], injected["hp"])
                self.assertEqual(played["max"], injected["max"])
        self.assertEqual(measured, LIFETIME_HP_LOSS_AT_FIRST_TICK)


class PerceptionDisagreementListTest(unittest.TestCase):
    """The complete, pinned list of disagreements that matter to perception."""

    def test_row_stats_identity_always_agrees(self):
        for card in body_cards():
            with self.subTest(card=card):
                measured = measure(card)
                if card in SURFACES_MORPHED:
                    for key in ("id", "name"):
                        self.assertEqual(injected_body(measured, key)["row"],
                                         SURFACES_MORPHED[card])
                    continue
                self.assertEqual(measured["play"][0]["row"],
                                 injected_body(measured, "id")["row"])
                self.assertEqual(measured["play"][0]["row"],
                                 injected_body(measured, "name")["row"])

    def test_the_card_label_differences_are_pinned(self):
        by_id = {}
        by_name = {}
        for card in body_cards():
            if card in SURFACES_MORPHED:
                continue
            measured = measure(card)
            injected = injected_body(measured, "id")
            if measured["play"][0]["card"] != injected["card"]:
                by_id[card] = (measured["play"][0]["card"], injected["card"])
            named = injected_body(measured, "name")
            if measured["play"][0]["card"] != named["card"]:
                by_name[card] = (measured["play"][0]["card"], named["card"])
        self.assertEqual(by_id, INJECT_ID_CARD_DIFFS)
        self.assertEqual(by_name, INJECT_NAME_CARD_DIFFS)

    def test_kind_follows_is_building_on_both_paths(self):
        for card in body_cards():
            with self.subTest(card=card):
                measured = measure(card)
                played = measured["play"][0]
                injected = injected_body(measured, "id")
                row = resolve_card_row(played["row"])
                data = ALL_CARDS.get(row) or {}
                # play_card has the placed-building membership fallback; inject
                # reads only the generated column until the data lands.
                play_want = ("building"
                             if data.get("is_building")
                             or row in PLACED_BUILDINGS
                             or card in PLACED_BUILDINGS
                             else "troop")
                inject_want = "building" if data.get("is_building") else "troop"
                if card in SURFACES_MORPHED:
                    inject_want = "building"
                self.assertEqual(played["kind"], play_want, card)
                self.assertEqual(injected["kind"], inject_want, card)

    def test_the_perception_relevant_disagreement_list_is_complete(self):
        """Row name (23 by id, 4 by name), tile (2), first-tick HP (0)."""
        # 2026-12 (shipped tables merged with main's heal-spirit): + Heal (main)
        # by id; + FirespiritHut by name (now the reworked Furnace troop).
        # New-cards hooks: MergeMaiden by id (its body is labelled by its option
        # row); TriWizards left (an event card the ladder refuses).
        # GoblinDrill left the by-name list: inject(name) now makes the
        # surfaced building.
        self.assertEqual(len(INJECT_ID_CARD_DIFFS), 23)
        self.assertEqual(len(INJECT_NAME_CARD_DIFFS), 4)
        # GoblinDrill joined: its dig tunnels from the King like the Miner.
        self.assertEqual(set(UNDERGROUND), {"Miner", "GoblinDrill"})
        self.assertEqual(len(LIFETIME_HP_LOSS_AT_FIRST_TICK), 0)
        # No card disagrees on row identity, and the only tile disagreements
        # are the tunneller and the corner-snapped even-footprint building.
        self.assertEqual(set(CORNER_SNAPPED), {"Tesla"})
        for card in single_body_cards():
            if card in UNDERGROUND or card in CORNER_SNAPPED:
                continue
            played = measure(card)["play"][0]
            self.assertEqual((played["x"], played["y"]), (TILE_X, TILE_Y), card)


class BuildingKindTest(unittest.TestCase):
    """A placed building is a building: kind, entity, config and view agree."""

    PLAYED = tuple(sorted(
        {name for name in PLAYABLE if name in PLACED_BUILDINGS}
        | {"Elixir Collector"}))

    def test_every_placed_building_agrees_on_kind_entity_and_config(self):
        # 13 (was 15): the Goblin Drill card makes a tunnelling dig, not a
        # building, and the FirespiritHut key plays the reworked Furnace troop
        # (2026-12, shipped tables).
        self.assertGreaterEqual(len(self.PLAYED), 13)
        for card in self.PLAYED:
            with self.subTest(card=card):
                battle = Battle(decks=((card,) * 8, ("Knight",) * 8),
                                levels=(11, 11))
                battle.sides[0].elixir = 100000
                battle.sides[0].hand.slots[0] = battle._deck_index(0, card)
                before = {unit.id for unit in battle.units}
                self.assertTrue(battle.play_card(0, card, TILE_X, TILE_Y))
                battle.step()
                unit = [u for u in battle.units if u.id not in before][0]
                self.assertEqual(unit.kind, "building", card)
                self.assertTrue(unit.entity.building, card)
                self.assertTrue(unit.config.is_building, card)
                self.assertTrue(unit.view.building(), card)
                self.assertFalse(unit.entity.crown_tower, card)
                self.assertFalse(unit.view.crown_tower_target, card)

    def test_a_knight_is_a_troop_not_a_building(self):
        battle = Battle(decks=(("Knight",) * 8, ("Knight",) * 8), levels=(11, 11))
        battle.sides[0].elixir = 100000
        battle.sides[0].hand.slots[0] = battle._deck_index(0, "Knight")
        before = {unit.id for unit in battle.units}
        self.assertTrue(battle.play_card(0, "Knight", TILE_X, TILE_Y))
        battle.step()
        unit = [u for u in battle.units if u.id not in before][0]
        self.assertEqual(unit.kind, "troop")
        self.assertFalse(unit.entity.building)
        self.assertFalse(unit.config.is_building)
        self.assertFalse(unit.view.building())

    def test_every_generated_is_building_row_agrees_with_its_flags(self):
        rows = [row for row, data in ALL_CARDS.items() if data.get("is_building")]
        self.assertGreaterEqual(len(rows), 20)
        battle = Battle()
        for row in rows:
            with self.subTest(row=row):
                unit = Unit(battle, battle._new_id(), 0, "building",
                            TILE_X, TILE_Y, row, row_override=row)
                self.assertTrue(unit.entity.building, row)
                self.assertTrue(unit.config.is_building, row)
                self.assertTrue(unit.view.building(), row)
                self.assertFalse(unit.entity.crown_tower, row)


if __name__ == "__main__":
    unittest.main()
