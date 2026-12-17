"""500 seeded legal plays: exact spend, slot cycling, fifth-draw return and elixir.

The sweep drives ``Battle.play_card`` -- the same call a player's play makes --
on 25 seeded battles, 20 plays each.  Every battle deals both sides from the
pinned deck pool below: the 2.8 Hog Cycle deck, troop decks, building decks,
spell decks and decks carrying the Mirror.  A play is chosen uniformly from the
hand's affordable cards and aimed at a random legal tile: a random own-half tile
that ``Battle.can_place_troop`` accepts for the card (troop or building), and a random
tile anywhere in the arena for a spell (spells ignore placement).

The economy is advanced exactly as ``Battle.step`` advances it at the end of a
tick: the acting side's ``MatchSide.visit`` refills its hand (counting down the
timeline's next-card cooldown) and then regenerates elixir.  Unit movement and
combat are not simulated; this test is about the elixir/hand match state, so it
takes the same two calls ``Battle.step`` makes for that state without paying for
the rest of the tick.  Both sides play ten measured cards a battle.  After the
measured plays, a short drain phase keeps playing legal cards (not measured)
until every measured card has actually been drawn back into the hand.

For each measured play the test asserts, with the exact seed/battle/play/side
and hand state in the failure message:

* exactly ``cost * 10000`` came off ``spend`` and off ``elixir``;
* the slot holding the played deck index empties and the index goes to the back
  of the queue;
* the card returns on the fifth draw after its play (zero-based draw p + 4);
* ``plays`` gains one record, which is the exact play tuple; and
* the side's elixir is ``start + generation - spent`` at that instant.

The aggregate totals below are the measured result of the pinned seed list.  A
different total is a change in the play path, the timeline or the deck pool, not
noise: every seed is fixed and the deck schedule is deterministic.

Mirror is present in the pool as a paid, cycling play that repeats the side's
last card (crforge MirrorItem): it charges its own cost plus the repeated card's,
capped at MAX_MANA, is unplayable before the side has played anything, cycles
the Mirror's own slot and leaves ``last_played`` alone.  The sweep reads that
charge from ``Battle.play_cost``; ``can_play`` stays hand legality at the
card's own cost, as crforge's LadderMatch refuses an uncovered Mirror at play.

The deck pool has no two cards that resolve to the same body row.  It was kept
that way because ``Battle._deck_index`` matched a card *or its resolved row*, so
``Skeletons`` and ``SkeletonArmy`` (both ``Skeleton``) could cycle each other's
slot; the exact card name now wins (fuzz F9, docs/FUZZ.md), so the restriction
is no longer load-bearing, and the pool is left as pinned.
"""

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle, HOG_CYCLE_2_8, MAX_MANA, TICK_MS
from crsim.card_data import PROJECTILES
from crsim.card_data_all import PROJECTILES as ALL_PROJECTILES
from crsim.card_data_all import SPELL_CARDS, resolve
from crsim.deploy_mask import board_from_battle, relocate

# 25 explicit seeds, one per battle.  The hex values are part of the pin.
SEEDS = (
    0x5EED0000, 0x5EED0001, 0x5EED0002, 0x5EED0003, 0x5EED0004,
    0x5EED0005, 0x5EED0006, 0x5EED0007, 0x5EED0008, 0x5EED0009,
    0x5EED000A, 0x5EED000B, 0x5EED000C, 0x5EED000D, 0x5EED000E,
    0x5EED000F, 0x5EED0010, 0x5EED0011, 0x5EED0012, 0x5EED0013,
    0x5EED0014, 0x5EED0015, 0x5EED0016, 0x5EED0017, 0x5EED0018,
)
PLAYS_PER_BATTLE = 20
MEASURED_PLAYS = len(SEEDS) * PLAYS_PER_BATTLE

DECK_POOL = (
    HOG_CYCLE_2_8,
    ("Knight", "Archer", "Giant", "Musketeer", "Valkyrie", "MiniPekka",
     "HogRider", "Bomber"),
    ("Goblins", "SpearGoblins", "Skeletons", "Minions", "BabyDragon", "Wizard",
     "Prince", "GiantSkeleton"),
    ("Witch", "Barbarians", "Golem", "Balloon", "DarkPrince", "ThreeMusketeers",
     "LavaHound", "Bowler"),
    ("Cannon", "Tesla", "Mortar", "InfernoTower", "BombTower", "Xbow",
     "Tombstone", "GoblinHut"),
    ("GoblinCage", "GoblinDrill", "GoblinPartyHut", "Elixir Collector",
     "FirespiritHut", "BarbarianLauncher", "BarbarianHut", "Tombstone"),
    ("Zap", "Arrows", "Fireball", "Rocket", "Poison", "Freeze", "Log",
     "Snowball"),
    ("Lightning", "Earthquake", "Tornado", "BarbLog", "Heal", "Rage",
     "RoyalDelivery", "GoblinBarrel"),
    ("Mirror", "Knight", "Zap", "Cannon", "Giant", "Arrows", "Musketeer",
     "Skeleton"),
    ("Mirror", "HogRider", "FireballSpell", "LogProjectileRolling", "IceSpirits",
     "Skeleton", "Cannon", "Knight"),
    ("Miner", "GoblinDrill", "Wallbreakers", "Bats", "SpearGoblins", "Skeletons",
     "Zap", "Poison"),
    ("HogRider", "Musketeer", "IceSpirits", "Skeleton", "Cannon",
     "FireballSpell", "LogProjectileRolling", "GoblinCage"),
    ("RoyalGiant", "RoyalHogs", "RoyalRecruits", "Fisherman", "Hunter", "Zap",
     "Fireball", "Arrows"),
    ("Pekka", "BattleRam", "Prince", "DarkPrince", "Musketeer", "ElectroWizard",
     "Zap", "Fireball"),
)

BUILDING_NAMES = frozenset((
    "Cannon", "Tesla", "Mortar", "InfernoTower", "BombTower", "Xbow",
    "Tombstone", "GoblinHut", "GoblinCage", "GoblinDrill", "GoblinPartyHut",
    "Elixir Collector", "FirespiritHut", "BarbarianLauncher", "BarbarianHut",
))
BUILDING_ROWS = frozenset(resolve(name) for name in BUILDING_NAMES)
SPELL_ROWS = frozenset(("FireballSpell", "LogProjectileRolling"))

# The pinned aggregate result of the 500 measured plays.  ``spent``,
# ``generation`` and ``elixir`` are (side 0, side 1); they are measured at the
# end of each battle's measured phase, before the unmeasured drain plays.
#
# Re-pinned 2026-11-30 after the Mirror port: a Mirror now charges its cost
# plus the repeated card's (it was charged its own 1 alone) and is unplayable
# before a side's first play, so spend rose and the seeded play order shifted
# (was spent (6330000, 6740000), mirror 14). Every per-play invariant held.
#
# real game > crforge (2026-12): Heal is now the Heal Spirit troop (d596cca),
# so its 10 measured plays are troops placed on the troop path, which moves
# the seeded play order in the Heal-deck battles (verified: the pre-d596cca
# rows reproduce the old pins on this engine). Every per-play invariant held;
# was spent (6450000, 6840000), generation (4960129, 5350276), elixir
# (10129, 10276), totals 13290000 / 10310405 / 20405, counts spell 148,
# building 74, troop 266.
#
# Re-measured 2026-12-02 (data-shipped merged with main 3efb6af: the shipped
# rows on top of main's rarity floor, Royal Delivery deploy and evolution work;
# the seeded play order moves). Every per-play invariant held; was spent
# (6420000, 6840000), generation (4930047, 5350276), elixir (10047, 10276),
# totals 13260000 / 10280323 / 20323, counts spell 139, building 74, troop 275,
# hog 173.
EXPECTED = {
    "plays": 500,
    "drain_plays": 200,
    "spent": (6450000, 6830000),
    "generation": (4960430, 5340486),
    "elixir": (10430, 10486),
    "spent_total": 13280000,
    "generation_total": 10300916,
    "elixir_total": 20916,
    # building 75 -> 74, troop 274 -> 275 (2026-12-01 shipped-table merge): the
    # FirespiritHut card plays the reworked Furnace_rework troop.
    "counts": {"spell": 142, "building": 70, "troop": 276,
               "mirror": 12, "hog": 171},
    "draws": (350, 350),
}


def is_spellish(name):
    """Whether a card is played without a troop/building placement check."""
    row = resolve(name)
    return (name in SPELL_CARDS or row in SPELL_CARDS
            or name in PROJECTILES or row in ALL_PROJECTILES
            or name in SPELL_ROWS or row in SPELL_ROWS)


def category(name):
    """The sweep bucket a card belongs to."""
    if name == "Mirror":
        return "mirror"
    if is_spellish(name):
        return "spell"
    if name in BUILDING_NAMES or resolve(name) in BUILDING_ROWS:
        return "building"
    return "troop"


def is_hog_card(name):
    return name in HOG_CYCLE_2_8 or resolve(name) in {resolve(row)
                                                      for row in HOG_CYCLE_2_8}


def decks_for(battle_no, rng):
    """The pinned first three pairings, then a seeded deck pair from the pool."""
    if battle_no == 0:
        return HOG_CYCLE_2_8, HOG_CYCLE_2_8
    if battle_no == 1:
        return DECK_POOL[7], DECK_POOL[5]
    if battle_no == 2:
        return DECK_POOL[2], DECK_POOL[9]
    return (DECK_POOL[rng.randrange(len(DECK_POOL))],
            DECK_POOL[rng.randrange(len(DECK_POOL))])


class SpendCycleSweep:
    """Runs the seeded sweep and keeps every counter the pins refer to."""

    def __init__(self):
        self.generation = [0, 0]
        self.draws = [0, 0]
        self.pending = [{}, {}]
        self.plays = 0
        self.drain_plays = 0
        self.counts = {"spell": 0, "building": 0, "troop": 0, "mirror": 0,
                       "hog": 0}
        self.measured_spent = [0, 0]
        self.measured_generation = [0, 0]
        self.measured_elixir = [0, 0]
        self.battle = None
        self.battle_no = -1
        self.play_no = -1
        self.seed = 0
        self.rng = None
        self.start_elixir = [0, 0]
        self.gen_base = [0, 0]

    # -- reproduction -------------------------------------------------------

    def context(self, side, card=None, x=None, y=None):
        battle = self.battle
        state = battle.sides[side]
        return ("seed=0x%08X battle=%d play=%d side=%d card=%r tile=(%r, %r) "
                "hand=%r queue=%r elixir=%d spent=%d generation=%d draws=%d"
                % (self.seed, self.battle_no, self.play_no, side, card, x, y,
                   state.hand.slots, state.hand.queue, state.elixir,
                   state.spent, self.generation[side], self.draws[side]))

    # -- the match's economy tick ------------------------------------------

    def tick(self, side):
        """One ``Battle.step`` tail for one king: refill, then regenerate."""
        battle = self.battle
        state = battle.sides[side]
        before = (state.elixir, state.spent, state.wasted)
        battle.tick += 1
        battle.time_ms = battle.tick * TICK_MS
        battle.timeline.set_crowns_equal(True)
        battle.timeline.advance(battle.tick)
        refilled = state.visit(battle.timeline, MAX_MANA)
        after = (state.elixir, state.spent, state.wasted)
        self.generation[side] += ((after[0] - before[0])
                                  + (after[1] - before[1])
                                  + (after[2] - before[2]))
        if refilled >= 0:
            drawn = state.hand.slots[refilled]
            played_at = self.pending[side].pop(drawn, None)
            if played_at is not None:
                draw = self.draws[side]
                if draw != played_at + 4:
                    raise AssertionError(
                        "fifth-draw return failed: index %d returned on draw %d, "
                        "played at draw %d; %s"
                        % (drawn, draw, played_at, self.context(side)))
            self.draws[side] += 1

    # -- tile selection -----------------------------------------------------

    def legal_tile(self, side, card):
        if card == "Mirror":
            # The Mirror is played where the card it repeats would be legal.
            last = self.battle.sides[side].last_played
            if last is not None:
                card = last.name
        if is_spellish(card):
            # A spell ignores placement; every in-arena tile is legal. The
            # arena is 36 x 64 cells of 500 units: the draw was scaled by 1000,
            # so most spell tiles were off the arena, which play_card now
            # refuses (fuzz F6, docs/FUZZ.md). Same RNG calls, cell centres.
            return (self.rng.randrange(36) * 500 + 250,
                    self.rng.randrange(64) * 500 + 250)
        row = resolve(card)
        low_y, high_y = (1000, 15000) if side == 0 else (17000, 31000)
        for _ in range(400):
            x = self.rng.randrange(500, 35501, 500)
            y = self.rng.randrange(low_y, high_y, 500)
            if self.battle.can_place_troop(side, x, y, card):
                return x, y
        # A very full own half still has tiles; scan deterministically rather
        # than looping on the random sampler forever.
        for y in range(low_y, high_y, 500):
            for x in range(500, 35501, 500):
                if self.battle.can_place_troop(side, x, y, card):
                    return x, y
        raise AssertionError("no legal tile for %r; %s"
                             % (card, self.context(side, card)))

    # -- one play -----------------------------------------------------------

    def affordable(self, side):
        state = self.battle.sides[side]
        # can_play is hand legality at the card's own cost; the Mirror's item
        # cost (its cost plus the repeated card's) is what play_card charges.
        return [index for index in state.hand.slots
                if index >= 0
                and self.battle.can_play(side, state.deck[index].name)
                and self._affords(side, state.deck[index].name)]

    def _affords(self, side, name):
        cost = self.battle.play_cost(side, name)
        return cost is not None and self.battle.sides[side].whole_elixir() >= cost

    def play(self, side, track):
        """Plays one random affordable card and checks the play's invariants."""
        state = self.battle.sides[side]
        waited = 0
        while not self.affordable(side):
            self.tick(side)
            waited += 1
            if waited > 100000:
                raise AssertionError("never affordable; %s"
                                     % self.context(side))

        index = self.rng.choice(self.affordable(side))
        name = state.deck[index].name
        expected_index = self.battle._deck_index(side, name)
        slot = state.hand.slot_of(expected_index)
        cost = self.battle.play_cost(side, name)
        x, y = self.legal_tile(side, name)
        spent_before = state.spent
        elixir_before = state.elixir
        plays_before = len(self.battle.plays)
        # Battle.play_card places through deploy_mask (crforge
        # CardPlacement.place): a troop snaps to its tile centre (-1 x on the
        # left half), a spell lands on its tile centre, so the record holds the
        # landing point.  A Mirror's record keeps the commanded point (its
        # repeat is placed by the re-entered play).
        landed = (x, y) if name == "Mirror" else relocate(
            side, name, x, y, board_from_battle(self.battle))

        accepted = self.battle.play_card(side, name, x, y)
        message = self.context(side, name, x, y)
        if not accepted:
            raise AssertionError("play_card refused; " + message)
        if slot < 0 or expected_index < 0:
            raise AssertionError("played card was not in the hand; " + message)
        if name != "Mirror" and cost != state.deck[expected_index].cost:
            raise AssertionError(
                "name cost %d is not the hand row's cost %d; %s"
                % (cost, state.deck[expected_index].cost, message))
        if state.spent - spent_before != cost * 10000:
            raise AssertionError(
                "spent %d, not cost*10000=%d; %s"
                % (state.spent - spent_before, cost * 10000, message))
        if elixir_before - state.elixir != cost * 10000:
            raise AssertionError(
                "elixir fell %d, not cost*10000=%d; %s"
                % (elixir_before - state.elixir, cost * 10000, message))
        if state.hand.slots[slot] != -1:
            raise AssertionError(
                "played slot %d did not empty (now %r); %s"
                % (slot, state.hand.slots, message))
        if state.hand.queue[-1] != expected_index:
            raise AssertionError(
                "queue tail %r, not played index %d; %s"
                % (state.hand.queue[-1], expected_index, message))
        if len(self.battle.plays) != plays_before + 1:
            raise AssertionError(
                "plays grew by %d, not one; %s"
                % (len(self.battle.plays) - plays_before, message))
        if self.battle.plays[-1] != (self.battle.time_ms, side, name) + tuple(landed):
            raise AssertionError(
                "play record %r is not the expected tuple; %s"
                % (self.battle.plays[-1], message))

        total = (self.start_elixir[side]
                 + (self.generation[side] - self.gen_base[side])
                 - state.spent)
        if state.elixir != total:
            raise AssertionError(
                "elixir %d, not start %d + generation %d - spent %d = %d; %s"
                % (state.elixir, self.start_elixir[side],
                   self.generation[side] - self.gen_base[side], state.spent,
                   total, message))

        if track:
            if expected_index in self.pending[side]:
                raise AssertionError(
                    "index %d played again before it returned; %s"
                    % (expected_index, message))
            self.pending[side][expected_index] = self.draws[side]

        refill_ticks = 0
        while state.hand.slots[slot] == -1:
            self.tick(side)
            refill_ticks += 1
            if refill_ticks > 100:
                raise AssertionError("slot did not refill; " + message)
        return name, cost

    def run(self):
        for battle_no, seed in enumerate(SEEDS):
            self.battle_no = battle_no
            self.seed = seed
            self.rng = random.Random(seed)
            deck0, deck1 = decks_for(battle_no, self.rng)
            self.battle = Battle(decks=(deck0, deck1), seed=seed)
            self.start_elixir = [state.elixir for state in self.battle.sides]
            self.gen_base = list(self.generation)
            side = 0
            for play_no in range(PLAYS_PER_BATTLE):
                self.play_no = play_no
                name, _cost = self.play(side, track=True)
                self.plays += 1
                self.counts[category(name)] += 1
                if is_hog_card(name):
                    self.counts["hog"] += 1
                side ^= 1

            for s in (0, 1):
                self.measured_spent[s] += self.battle.sides[s].spent
                self.measured_generation[s] += (self.generation[s]
                                                - self.gen_base[s])
                self.measured_elixir[s] += self.battle.sides[s].elixir

            # Drain every measured play's fifth draw.  These plays are legal and
            # checked too, but are not part of the 500 pinned measured plays.
            for s in (0, 1):
                self.play_no = PLAYS_PER_BATTLE
                drained = 0
                while self.pending[s]:
                    self.play(s, track=False)
                    self.drain_plays += 1
                    drained += 1
                    if drained > 8:
                        raise AssertionError(
                            "drain did not clear pending %r; seed=0x%08X "
                            "battle=%d side=%d"
                            % (self.pending[s], seed, battle_no, s))
        return self.result()

    def result(self):
        total_spent = sum(self.measured_spent)
        total_generation = sum(self.measured_generation)
        total_elixir = sum(self.measured_elixir)
        return {
            "plays": self.plays,
            "drain_plays": self.drain_plays,
            "spent": tuple(self.measured_spent),
            "generation": tuple(self.measured_generation),
            "elixir": tuple(self.measured_elixir),
            "spent_total": total_spent,
            "generation_total": total_generation,
            "elixir_total": total_elixir,
            "counts": dict(self.counts),
            "draws": tuple(self.draws),
        }


class SpendCycleSweepTest(unittest.TestCase):
    """The 500-play sweep and its pinned aggregate."""

    def test_500_seeded_plays_pin_spend_generation_and_cycle(self):
        result = SpendCycleSweep().run()
        for key in ("plays", "drain_plays", "spent", "generation", "elixir",
                    "spent_total", "generation_total", "elixir_total",
                    "counts", "draws"):
            self.assertEqual(result[key], EXPECTED[key],
                             "aggregate %s changed: %r, pinned %r"
                             % (key, result[key], EXPECTED[key]))

        # The pool really covered each requested kind, not just the totals.
        for kind in ("spell", "building", "troop", "mirror", "hog"):
            self.assertGreater(result["counts"][kind], 0, kind)

        # The two sides together pay for the whole measured sweep, and the
        # conserved identity holds on the aggregate too.
        self.assertEqual(result["spent_total"],
                         sum(result["spent"]))
        self.assertEqual(result["generation_total"],
                         sum(result["generation"]))
        self.assertEqual(result["elixir_total"],
                         sum(result["elixir"]))
        self.assertEqual(
            result["elixir_total"],
            len(SEEDS) * 2 * 60000
            + result["generation_total"] - result["spent_total"],
            "aggregate start + generation - spend did not conserve elixir")

    def test_the_seed_list_is_the_pinned_contiguous_block(self):
        self.assertEqual(len(SEEDS), 25)
        self.assertEqual(list(SEEDS),
                         [0x5EED0000 + offset for offset in range(25)])

    def test_every_deck_has_unique_resolved_rows(self):
        """Names identify their own slot; the alias collision is not in the pool."""
        collisions = []
        for number, deck in enumerate(DECK_POOL):
            rows = [resolve(name) for name in deck]
            if len(set(rows)) != len(rows):
                collisions.append((number, deck, rows))
        self.assertEqual(collisions, [])


if __name__ == "__main__":
    unittest.main()
