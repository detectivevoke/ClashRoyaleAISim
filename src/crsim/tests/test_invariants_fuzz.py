"""Invariant fuzz: a fast smoke of tools/fuzz_engine.py plus the reproducers it found.

The fuzzer (``python tools/fuzz_engine.py``, documented in docs/FUZZ.md) plays random seeded
battles over the whole card pool and checks the engine's invariants after every play and
every tick: no exception, hit points in [0, max], every unit inside the arena and out of the
water, elixir in [0, 10] and conserved, the hand a permutation of the deck, crowns that agree
with the dead towers, dead units that never act, determinism and fork independence.

``SmokeTest`` runs a handful of deterministic seeds, shortened, that pass on the current
engine: a regression in any invariant fails it. ``KnownFailures`` replays each minimal
reproducer in ``data/fuzz_repros`` (one per root cause, shrunk by the fuzzer); each is an
``expectedFailure`` until its owner fixes the cause, at which point the test passes
unexpectedly and the decorator (and the doc's row) must be removed.
"""

import copy
import json
import os
import sys
import unittest

_TESTS = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_TESTS)))
sys.path.insert(0, os.path.join(_ROOT, "src"))
sys.path.insert(0, os.path.join(_ROOT, "tools"))

import fuzz_engine as F  # noqa: E402

REPROS = os.path.join(_TESTS, "data", "fuzz_repros")

# (seed, tick cap): campaign seeds that ran clean, cut short so the class stays fast. The
# generated actions are a pure function of the seed and the board, so a cut run is a prefix
# of the campaign's run. SMOKE_FORK and SMOKE_FOLD cover the fork and the event-log fold.
# Seed 98 was replaced by 101 on 2026-12-01 (bounds-fix): after main drifted, seed 98's
# generated game now aims an Earthquake at y = 32010, which is F6 (still open, pinned by
# test_spell_outside_arena_accepted), not a smoke regression.
SMOKE_BATTLES = ((7, 450), (33, 450), (95, 450), (101, 450))
SMOKE_FORK = ((171, 120), (480, 280))
SMOKE_FOLD = ((136, 0), (165, 0))


def _signatures(failures):
    return sorted({failure["signature"] for failure in failures})


class SmokeTest(unittest.TestCase):
    """Seeds that pass today: any failure is a regression."""

    def _run(self, seed, ticks, kind=None):
        case = F.make_case(seed, kind)
        case["ticks"] = min(case["ticks"], ticks)
        failures, _ticks = F.check_case(case, generate=True)
        self.assertEqual(_signatures(failures), [], "seed %d: %s" % (
            seed, [(f["signature"], f["tick"], f["detail"]) for f in failures]))
        return case

    def test_random_battles_keep_every_invariant(self):
        for seed, ticks in SMOKE_BATTLES:
            with self.subTest(seed=seed):
                self._run(seed, ticks, "battle")

    def test_forked_battles_are_faithful_and_independent(self):
        for seed, ticks in SMOKE_FORK:
            with self.subTest(seed=seed):
                case = self._run(seed, ticks, "battle")
                self.assertIsNotNone(case["fork"])
                self.assertTrue(case["determinism"])

    def test_random_event_logs_fold_cleanly(self):
        for seed, ticks in SMOKE_FOLD:
            with self.subTest(seed=seed):
                self._run(seed, ticks, "fold")

    def test_a_replayed_case_hashes_identically(self):
        seed, ticks = SMOKE_BATTLES[0]
        case = F.make_case(seed, "battle")
        case["ticks"] = min(case["ticks"], ticks)
        case["fork"] = None
        _f, first, _t = F.run_battle(case, generate=True, hashing=True)
        _f, second, _t = F.run_battle(copy.deepcopy(case), hashing=True)
        self.assertEqual(first, second)
        self.assertTrue(first)

    def test_the_checker_catches_a_planted_violation(self):
        # The harness itself: a corrupted board must be reported, or a green smoke means
        # nothing.
        bridge = F._new_bridge(F.make_case(1, "battle"))
        checker = F.Checker(bridge.battle, "planted")
        bridge.battle.sides[0].elixir += 7
        tower = next(u for u in bridge.battle.units if u.kind == "princess")
        tower.hp.hit_points = tower.hp.maximum + 1
        bridge.battle.sides[1].hand.queue.append(0)
        checker.check_board(bridge.battle, "play")
        self.assertEqual(sorted({f["check"] for f in checker.failures}),
                         ["elixir_conservation", "hand_permutation", "hp_above_max"])


def _load(name):
    with open(os.path.join(REPROS, name), encoding="utf-8") as stream:
        return json.load(stream)


class KnownFailures(unittest.TestCase):
    """One minimal reproducer per root cause (docs/FUZZ.md). Each asserts the invariant
    holds, so it fails today; remove the decorator when the owner's fix lands."""

    def _assert_clean(self, name):
        case = _load(name)
        signature = case["expect"]["signature"]
        # F3's crowd-push water entries are kept by design and exempt from the default
        # checker (docs/FUZZ.md F3); its reproducer measures them with the strict check.
        # The default checker fails a water entry only when the unit stays (F12,
        # ground_unit_stuck_in_water); a water reproducer's signature is the strict one.
        strict = F.STRICT_WATER
        F.STRICT_WATER = strict or "water" in signature
        try:
            failures, _ticks = F.check_case(case)
        finally:
            F.STRICT_WATER = strict
        if signature.startswith("exception"):
            # An exception's signature carries a line number; any exception still fails.
            self.assertEqual([f["signature"] for f in failures
                              if f["check"].startswith("exception")], [])
        else:
            self.assertNotIn(signature, _signatures(failures))


def _known(name, doc, fixed=False):
    def test(self):
        self._assert_clean(name)
    test.__doc__ = doc
    return test if fixed else unittest.expectedFailure(test)


# test name -> (reproducer, root cause). docs/FUZZ.md has the trace, the evidence and the owner.
KNOWN = {
    "test_fallen_king_spell_projectile_crashes_impact": (
        "fallen_king_spell_projectile.json",
        "A spell projectile is owned by find_king(side); once that king is removed the owner is "
        "None and Battle._impact -> deal_area_damage dereferences None.target (battle.py)."),
    "test_fork_drops_charge_wiring": (
        "fork_drops_charge_wiring.json",
        "Bridge.fork calls Unit._setup_queries, which builds a fresh SelectionChain and fresh "
        "movement/hit queries: the charge queries movement.apply_row_columns installed (and the "
        "chain's dash context) are lost, so a charging BattleRam moves differently in the fork."),
    "test_fork_resets_tower_targeting": (
        "fork_resets_tower_targeting.json",
        "The same rebuilt SelectionChain loses a tower's targeting state: with a Ghost on the "
        "board the fork's Princess tower attacks where the original stands."),
    "test_pushed_ground_unit_walks_on_water": (
        "pushed_ground_unit_walks_on_water.json",
        "A ground unit pushed off the bank by its own crowd keeps walking on the river: "
        "Displacement/GridMove only test water for a deploying or stuck unit (crforge-faithful, "
        "crforge Displacement.java documents it). Kept by decision: the real game also lets crowd "
        "pushes carry troops over the river (docs/FUZZ.md F3); measured with the strict check."),
    "test_tornado_pulls_ground_unit_onto_water": (
        "tornado_pulls_ground_unit_onto_water.json",
        "A Tornado beside the river drags a ground unit onto water and it walks on from there."),
    "test_impact_spawn_left_on_water": (
        "impact_spawn_left_on_water.json",
        "A spell's impact spawn (RoyalDelivery's recruit; also GoblinBarrel, Graveyard) is created "
        "on a river cell: crforge CharacterSpawns relocates a ground child off water "
        "(Relocation.relocate) and rings use SpawnPassable; the port does neither."),
    "test_spell_outside_arena_accepted": (
        "spell_outside_arena_accepted.json",
        "Battle.play_card takes a spell at any point, even off the arena, and spends for it."),
    "test_empty_slot_plays_card_not_in_deck": (
        "empty_slot_plays_card_not_in_deck.json",
        "A card outside the deck gets _deck_index -1, and Hand.slot_of(-1) finds an EMPTY (-1) "
        "slot while the hand refills, so can_play is True and play(-1) plays deck[-1]."),
    "test_deck_index_conflates_cards_sharing_a_row": (
        "deck_index_conflates_shared_row.json",
        "_deck_index matches deck cards by resolved row, so Minions and MinionHorde (row Minion), "
        "Skeletons and SkeletonArmy, Lightning and GlobalLightning are one card: playing one "
        "cycles and charges the other."),
    "test_tornado_pull_leaves_arena": (
        "tornado_pull_leaves_arena.json",
        "A Tornado at the edge pulls a unit to a negative coordinate (x = -1)."),
    "test_pushback_leaves_arena": (
        "pushback_leaves_arena.json",
        "A Fireball's pushback shoves a GoldenKnight at the left edge to x = -389."),
    "test_little_prince_guard_spawned_on_water": (
        "little_prince_guard_spawned_on_water.json",
        "The Little Prince's Royal Rescue guard (ChampionGuard) was created on a river cell "
        "(found on main 06871a8, smoke seed 95); main's river/bounds fix (c521dd3) moves it."),
    "test_elixir_golem_kill_payout_unledgered": (
        "elixir_golem_kill_payout_unledgered.json",
        "Side 0 kills side 1's ElixirGolem (tick 182) and is paid 1 elixir "
        "(ManaOnDeathForOpponent, real game: the golem gives its opponent 1, golemites and "
        "blobs 0.5 each); collector pumps, ManaOnDeath and ability refunds likewise added "
        "elixir outside spent/regeneration, so elixir+spent+wasted drifted by the payout. "
        "Fixed (fuzz-fix-2): every non-regeneration payout goes through MatchSide.gain, "
        "which counts it in side.earned, and the checker closes the ledger with it."),
    "test_line_arrow_flies_past_edge": (
        "line_arrow_flies_past_edge.json",
        "A SuperEliteArcher near the right lane shoots a SuperEliteArcherArrow, a line body "
        "that flies its 11000 ProjectileRange from the bow toward the aim (crforge "
        "ProjectileEntity.aim; real game: Elite/Magic Archer arrows fly through and past), "
        "so it passes x = 22000, 4000 beyond the edge. Not an engine fault: the checker "
        "now bounds a line body by its range from its start (projectile_past_range), as "
        "it exempts the rolling Log."),
    "test_mirror_classified_by_own_mask": (
        "mirror_classified_by_own_mask.json",
        "Side 1 plays Mirror (repeating Skeletons) at x = -1. play_card refuses it, rightly: "
        "the repeat is placed by the Skeletons' deploy rule. The checker had asked "
        "can_place_troop with the Mirror row's own mask, which accepts the point, and "
        "reported legal_play_refused. Fixed in the classifier (the env's _placed_card "
        "already resolves the Mirror)."),
    "test_hero_effect_kill_left_on_board": (
        "hero_effect_kill_left_on_board.json",
        "In the rogue fork side 1's hero ability lands in AbilitySystem.after_units, which "
        "runs after Battle.step's two cleanups: the goblinstein_doctor it kills "
        "(champion_abilities._hit -> on_death) stays listed dead=True until the next "
        "step. Fixed: step runs _cleanup after after_units when a body died there."),
    "test_hero_effect_kill_left_on_board_bush": (
        "hero_effect_kill_left_on_board_bush.json",
        "The same after_units ordering with a SuspiciousBush (heroes Wizard, MegaMinion), "
        "campaign seed 66 at tick 2788."),
    "test_air_unit_leaves_arena": (
        "air_unit_leaves_arena.json",
        "An InfernoDragon at the left edge ends up at x < 0 while attacking."),
}

# Reproducers whose cause is fixed: they run as ordinary tests, so a regression fails them.
# docs/FUZZ.md names the fix and its own tests (test_river_and_bounds for F4, F5 and F8).
FIXED = {
    "test_fallen_king_spell_projectile_crashes_impact",
    "test_tornado_pulls_ground_unit_onto_water",
    "test_impact_spawn_left_on_water",
    "test_tornado_pull_leaves_arena",
    "test_pushback_leaves_arena",
    "test_air_unit_leaves_arena",
    # F6, F7 and F9: battle.py play_card / can_play / _deck_index (docs/FUZZ.md).
    "test_spell_outside_arena_accepted",
    "test_empty_slot_plays_card_not_in_deck",
    "test_deck_index_conflates_cards_sharing_a_row",
    "test_little_prince_guard_spawned_on_water",
    # fuzz-fix-2 (2026-12-02, READY_CHECKLIST S4).
    "test_elixir_golem_kill_payout_unledgered",
    "test_line_arrow_flies_past_edge",
    "test_mirror_classified_by_own_mask",
    "test_hero_effect_kill_left_on_board",
    "test_hero_effect_kill_left_on_board_bush",
    # F2: Bridge.fork is one exact deep copy now (test_fork_fidelity).
    "test_fork_drops_charge_wiring",
    "test_fork_resets_tower_targeting",
}

# Reproducers that no longer reproduce although their behaviour is kept by decision,
# so neither an expected failure nor a regression test fits them.
NO_LONGER_REPRODUCES = {
    # Since units face forward from creation (crforge CharacterEntity.createView,
    # replay-reds 2026-12-02) this crowd no longer pushes the unit off the bank; crowd
    # pushes over the river stay allowed (docs/FUZZ.md F3). Re-shrink a new
    # reproducer if the strict check is wanted again.
    "test_pushed_ground_unit_walks_on_water",
}

for _name, (_file, _doc) in KNOWN.items():
    _test = _known(_file, _doc, _name in FIXED)
    if _name in NO_LONGER_REPRODUCES:
        _test = unittest.skip("reproducer no longer triggers; behaviour kept (FUZZ F3)")(
            _known(_file, _doc, True))
    setattr(KnownFailures, _name, _test)


class SpawnedOnWater(unittest.TestCase):
    """docs/FUZZ.md F12: a ring or single death child made on the river is crforge-faithful
    (SpawnPlacement.ring places with an always-true passable test; deathSpawnRow's single
    child that finds no passable point stands at x + 1) and walks off; the default checker
    only fails a ground unit that keeps walking on the water (ground_unit_stuck_in_water);
    one standing or attacking there is F3's kept behaviour."""

    def _run(self, name, strict):
        saved = F.STRICT_WATER
        F.STRICT_WATER = strict
        try:
            failures, _ticks = F.check_case(_load(name))
        finally:
            F.STRICT_WATER = saved
        return _signatures(failures)

    def test_ring_and_death_children_on_the_river_walk_off(self):
        for name, signature in (
                # SuperWitch on the bank (16999, 14999): a Skeleton of her ring at
                # (15519, 15724), on the river.
                ("ring_spawn_on_water_walks_off.json",
                 "ground_unit_clips_water|spawned_in_water"),
                # A SkeletonBalloon killed over the river drops its SkeletonContainerNew at
                # (8560, 16364).
                ("death_spawn_on_water_walks_off.json",
                 "ground_unit_in_water|spawned_in_water")):
            with self.subTest(name=name):
                self.assertIn(signature, self._run(name, True))
                self.assertEqual(self._run(name, False), [])

    def test_a_unit_that_stays_on_the_water_fails(self):
        bridge = F._new_bridge(F.make_case(1, "battle"))
        battle = bridge.battle
        checker = F.Checker(battle, "planted")
        unit = next(u for u in battle.units if u.kind == "princess")
        unit.entity.x, unit.entity.y = 4750, 15750
        unit.movement_config.jump_enabled = False
        for _ in range(F.WATER_STUCK_TICKS + 1):
            checker.check_board(battle, "step")
        # standing on the water (a token dropped there, a pushed troop attacking) is kept
        self.assertEqual(_signatures(checker.failures), [])
        unit.entity.state = F.S.MOVING
        for _ in range(F.WATER_STUCK_TICKS + 1):
            checker.check_board(battle, "step")
        self.assertIn("ground_unit_stuck_in_water|present_at_start",
                      _signatures(checker.failures))


class ElixirLedger(unittest.TestCase):
    """Every elixir payout that is not the regeneration is counted in MatchSide.earned."""

    def test_gain_counts_earned_and_wastes_the_excess(self):
        from crsim.match_side import MatchSide, SCALE
        side = MatchSide([], 9)
        side.gain(2 * SCALE, 10)
        self.assertEqual((side.elixir, side.earned, side.wasted), (10 * SCALE, 2 * SCALE, SCALE))
        self.assertEqual(side.elixir + side.spent + side.wasted, 9 * SCALE + side.earned)

    def test_an_ability_refund_is_earned(self):
        # Campaign seed 5 (hero IceGolemite): a refunded 2-elixir ability left the ledger
        # 2 elixir over before the refund went through gain.
        case = F.make_case(5, "battle")
        case["ticks"] = 400
        failures, _ticks = F.check_case(case, generate=True)
        self.assertNotIn("elixir_conservation|step", _signatures(failures))


class DeckSlotIdentity(unittest.TestCase):
    """F9 for the other pairs the campaign saw: each card of a pair that summons one row
    charges its own cost and cycles its own slot."""

    def test_cards_sharing_a_row_charge_and_cycle_themselves(self):
        from crsim.bridge import Bridge
        from crsim.match_side import SCALE
        deck = ("Skeletons", "SkeletonArmy", "Lightning", "GlobalLightning",
                "Knight", "Archers", "Giant", "Fireball")
        for card, point in (("Skeletons", (4500, 25500)), ("SkeletonArmy", (4500, 25500)),
                            ("Lightning", (9000, 9000)), ("GlobalLightning", (9000, 9000))):
            with self.subTest(card=card):
                battle = Bridge(decks=(deck, deck), seed=3, start_cooldown=False).battle
                side = battle.sides[0]
                side.hand.slots = [0, 1, 2, 3]
                side.hand.queue = [4, 5, 6, 7]
                side.elixir = 10 * SCALE
                index = [c.name for c in side.deck].index(card)
                self.assertTrue(battle.play_card(0, card, *point))
                self.assertEqual(10 * SCALE - side.elixir, battle._cost(card) * SCALE)
                self.assertNotIn(index, side.hand.slots)
                self.assertEqual(sum(1 for slot in side.hand.slots if slot < 0), 1)

    def test_a_shipped_card_outside_the_deck_does_not_borrow_a_row_mate(self):
        # Campaign seed 180 (2026-12-02): side 0 holds Lightning, not GlobalLightning; a
        # GlobalLightning play matched Lightning by row and was accepted and charged.
        from crsim.bridge import Bridge
        from crsim.match_side import SCALE
        deck = ("InfernoTower", "LavaHound", "Bomber", "Lightning",
                "Assassin", "GoblinPartyHut", "Berserker", "SuspiciousBush")
        battle = Bridge(decks=(deck, deck), seed=3, start_cooldown=False).battle
        side = battle.sides[0]
        side.hand.slots = [3, 0, 1, 2]
        side.hand.queue = [4, 5, 6, 7]
        side.elixir = 10 * SCALE
        self.assertEqual(battle._deck_index(0, "GlobalLightning"), -1)
        self.assertFalse(battle.can_play(0, "GlobalLightning"))
        self.assertFalse(battle.play_card(0, "GlobalLightning", 9000, 9000))
        self.assertEqual(side.elixir, 10 * SCALE)
        # a row name still finds its card
        self.assertEqual(battle._deck_index(0, "Bomber"), 2)

    def test_spirit_empress_legality_follows_its_option_cost(self):
        # Campaign seeds 38/56/60/99/186 (2026-12-02): play_card took a MergeMaiden at
        # 3 elixir (the 3-cost option on foot) while can_play/play_cost read the
        # catalogue's 6, so the env's mask hid a legal play.
        from crsim.bridge import Bridge
        from crsim.match_side import SCALE
        deck = ("MergeMaiden", "Knight", "Archers", "Giant",
                "Fireball", "Arrows", "Bats", "Zap")
        for elixir, cost in ((2, 3), (3, 3), (5, 3), (6, 6), (9, 6)):
            with self.subTest(elixir=elixir):
                battle = Bridge(decks=(deck, deck), seed=3, start_cooldown=False).battle
                side = battle.sides[0]
                side.hand.slots = [0, 1, 2, 3]
                side.hand.queue = [4, 5, 6, 7]
                side.elixir = elixir * SCALE
                self.assertEqual(battle.play_cost(0, "MergeMaiden"), cost)
                legal = elixir >= cost
                self.assertEqual(battle.can_play(0, "MergeMaiden"), legal)
                self.assertEqual(battle.play_card(0, "MergeMaiden", 9000, 25000), legal)
                self.assertEqual(side.elixir, (elixir - cost if legal else elixir) * SCALE)

    def test_a_display_name_or_key_finds_its_own_card(self):
        # "Skeleton Army" resolves to the Skeleton row, as Skeletons does: the shipped
        # card (card_aliases.shipped_card) picks the slot before the row.
        from crsim.bridge import Bridge
        deck = ("Skeletons", "SkeletonArmy", "Minions", "MinionHorde",
                "Knight", "Archers", "Giant", "Fireball")
        battle = Bridge(decks=(deck, deck), seed=3, start_cooldown=False).battle
        names = [c.name for c in battle.sides[0].deck]
        for spelling, card in (("Skeleton Army", "SkeletonArmy"),
                               ("skeleton-army", "SkeletonArmy"),
                               ("skeletons", "Skeletons"),
                               ("minion-horde", "MinionHorde"),
                               ("Minions", "Minions")):
            with self.subTest(spelling=spelling):
                self.assertEqual(names[battle._deck_index(0, spelling)], card)


class TiebreakerKingDeath(unittest.TestCase):
    """Campaign seed 1370 (king_dead_match_running at tick 6075), reduced by hand: the
    shrinker needs a 6000-tick run per trial, so the reproducer drives the clock instead."""

    def test_a_king_the_tiebreaker_drains_ends_the_match_on_that_tick(self):
        # Battle.step runs _cleanup, _check_win (whose tiebreaker drain takes the king to 0)
        # and _cleanup again (which kills it): the step ends with a dead king and the match
        # still running, and only the next step's _check_win ends it.
        from crsim.bridge import Bridge
        bridge = Bridge(seed=5)
        bridge.set_clock(6000)
        bridge.set_tower_hp(1, "king", 0.0001)
        bridge.step(1)
        kings = [u for u in bridge.battle.units if u.kind == "king" and not u.dead]
        self.assertEqual(len(kings), 1)
        self.assertTrue(bridge.battle.game_over)


if __name__ == "__main__":
    unittest.main()
