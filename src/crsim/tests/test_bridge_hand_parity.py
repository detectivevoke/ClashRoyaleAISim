"""The bridge's hand API, end to end, against the three checked-in recordings.

What is measured here, and how it is pinned:

* ``set_hand`` then ``get_hand`` round-trips each recording's frame-0 hand, for
  both sides, using the scenario's own deck;
* the queue preview ``get_queue`` after a forced hand keeps the queue's
  existing order.  On a bridge dealt with the recording's ``player_words`` the
  forced frame-0 hand therefore previews exactly the recording's frame-0 queue,
  for all six recording/side pairs.  (Until the bridge-tools G1 fix, set_hand
  rebuilt the queue in deck-index order and all six previews differed.)  Every
  bridge in this file is dealt with the recording's ``player_words``;
* forced hands with a duplicate card, a card outside the deck, a nonsense name
  and an unknown numeric id are refused without mutating the hand, queue, deck
  or random source;
* twenty plays through ``Bridge.note_played_card`` and through
  ``Battle.play_card``, from the same forced hand and queue, produce identical
  slot/queue/cooldown state after every play and every step.  Each recording's
  two trajectories are pinned by a digest;
* one observed play at the Knight recording's own play tick (220) also matches
  the simulated play exactly, and its refill matches frame 221's hand and queue;
* ``note_played_card`` refuses (returns False, changes nothing) a card that is
  only in the queue, as the engine's ``play_card`` does.  Until bridge-tools G5
  it returned True, spent the elixir and left the hand uncycled.

No engine code is changed; these are measurements of the API as it stands.
"""

import gzip
import hashlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim import bridge as B
from crsim.battle import Battle

SRC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "replays")
GAMEDATA_PATH = os.path.join(SRC, "crsim", "data", "legacy", "gamedata.json")

RECORDINGS = ("knight", "real_ladder", "scripted_ladder")
SIDES = (0, 1)
LEVELS = {"knight": 1, "real_ladder": 16, "scripted_ladder": 11}

# Frame 0 of each recording, mapped through that scenario's deck order.
FRAME_ZERO_HANDS = {
    ("knight", 0): ("Arrows", "Archer", "Knight", "Goblins"),
    ("knight", 1): ("Musketeer", "Fireball", "Arrows", "Giant"),
    ("real_ladder", 0): ("Phoenix", "LavaHound", "Zap", "Barbarians"),
    ("real_ladder", 1): ("Log", "Skeletons", "Valkyrie", "Tesla"),
    ("scripted_ladder", 0): ("MegaMinion", "Minions", "Tombstone", "Miner"),
    ("scripted_ladder", 1): ("MegaKnight", "Tombstone", "RamRider", "SkeletonArmy"),
}

FRAME_ZERO_QUEUES = {
    ("knight", 0): ("Musketeer", "Minions", "Giant", "Fireball"),
    ("knight", 1): ("Knight", "Archer", "Minions", "Goblins"),
    ("real_ladder", 0): ("DartBarrell", "Tombstone", "GoblinCurse", "Miner"),
    ("real_ladder", 1): ("GoblinGang", "GoblinBarrel", "Princess", "IceSpirits"),
    ("scripted_ladder", 0): ("Arrows", "SkeletonArmy", "Lightning", "LavaHound"),
    ("scripted_ladder", 1): ("SkeletonWarriors", "ElectroGiant", "Assassin", "DarkWitch"),
}

# sha256(repr(rows)) for twenty plays, where a row is
# (play_index, played_card, hand, queue, cooldown_ms) after the refill step.
# Re-pinned by bridge-tools G1: the forced frame-0 hand now keeps the
# recording's dealt queue (it was the deck-order remainder), so every
# trajectory's preview, and with it each digest, moved.
CYCLE_DIGESTS = {
    ("knight", 0): "65fd44c28e21bf56ba208de957fda01bd360e80da6efd6cca1f66d4ef0300396",
    ("knight", 1): "35e2c82721c01061201b4bab67d17aef3cdea339153789ae8a14a92c99fc054e",
    ("real_ladder", 0): "783e87a7873ebeb66e9059d11f4d1a30be7cb90693e6eda5494c516956293510",
    ("real_ladder", 1): "f99c68e460079aeb728e222d91981cde3ead23aa0db40ec306db92e5b852704c",
    ("scripted_ladder", 0): "92c94ab9f9d6b945f3fb0c68ed728619a8809c4a84fc3c073e678ddc2acd8eda",
    ("scripted_ladder", 1): "a8e7d7d5ba37a444397641a66c8099b44533e9ebd924d573e5d53c56a310810f",
}

# The Knight recording's recorded play: command at tick 220, frame 221 after.
KNIGHT_PLAY_TICK = 220
KNIGHT_PLAY_SLOT = 2
KNIGHT_FRAME_221_HAND = ("Arrows", "Archer", "Musketeer", "Goblins")
KNIGHT_FRAME_221_QUEUE = ("Minions", "Giant", "Fireball", "Knight")

_CARD_NAMES = None
_SCENARIOS = {}
_FRAMES = {}


def card_names():
    """The shipped card id -> row name map the replay scenarios use."""
    global _CARD_NAMES
    if _CARD_NAMES is None:
        with open(GAMEDATA_PATH, encoding="utf-8") as stream:
            gamedata = json.load(stream)
        _CARD_NAMES = {int(card["id"]): card["name"]
                       for card in gamedata["items"]["spells"]
                       if card.get("id") is not None and card.get("name")}
    return _CARD_NAMES


def scenario(name):
    if name not in _SCENARIOS:
        with open(os.path.join(DATA, name + "_scenario.json"), encoding="utf-8") as stream:
            _SCENARIOS[name] = json.load(stream)
    return _SCENARIOS[name]


def frames(name):
    if name not in _FRAMES:
        with gzip.open(os.path.join(DATA, name + ".jsonl.gz"), "rt", encoding="utf-8") as stream:
            _FRAMES[name] = [json.loads(line) for line in stream]
    return _FRAMES[name]


def decks_of(name):
    names = card_names()
    plan = scenario(name)
    return tuple(tuple(names[card["d"]] for card in plan["battle"]["deck%d" % side]["sp"])
                 for side in SIDES)


def frame_cards(name, side, field):
    """A frame's hand/queue deck indices as row names."""
    deck = decks_of(name)[side]
    return tuple(deck[index] for index in frames(name)[0]["sides"][side][field])


def words_of(name):
    """The recording's player words, which reproduce its opening deal."""
    plan = scenario(name)
    return tuple(plan["battle"]["avatar%d" % side]["accountID.lo"] for side in SIDES)


def new_bridge(name, side=None):
    plan = scenario(name)
    level = LEVELS[name]
    bridge = B.Bridge(decks=decks_of(name), levels=(level, level),
                      king_levels=(level, level), seed=plan["rndSeed"],
                      player_words=words_of(name))
    if side is not None:
        assert bridge.set_hand(side, list(FRAME_ZERO_HANDS[(name, side)]))
    return bridge


def fingerprint(bridge, side):
    """Everything a refused set_hand must leave alone."""
    return (
        list(bridge.get_hand(side)),
        list(bridge.get_queue(side)),
        bridge.battle.random.state,
        [card.name for card in bridge.battle.sides[side].deck],
        list(bridge.battle.sides[side].hand.slots),
        list(bridge.battle.sides[side].hand.queue),
        bridge.battle.sides[side].hand.cooldown_ms,
    )


def hand_state(bridge, battle, side, deck):
    """The bridge's hand view beside the engine's, in the same row names."""
    engine_hand = [deck[index] if index >= 0 else None
                   for index in battle.sides[side].hand.slots]
    engine_queue = [deck[index] for index in battle.sides[side].hand.queue]
    return (list(bridge.get_hand(side)), list(bridge.get_queue(side)),
            bridge.battle.sides[side].hand.cooldown_ms,
            engine_hand, engine_queue, battle.sides[side].hand.cooldown_ms)


def hand_pair(name, side):
    """A bridge and a battle starting from the same forced hand and queue.

    The battle is built without ``player_words``, so it is given the bridge's
    forced hand, queue and cooldown rather than its own deal.
    """
    bridge = new_bridge(name, side)
    plan = scenario(name)
    level = LEVELS[name]
    battle = Battle(decks=decks_of(name), levels=(level, level),
                    king_levels=(level, level), seed=plan["rndSeed"])
    forced = bridge.battle.sides[side].hand
    battle.sides[side].hand.slots = list(forced.slots)
    battle.sides[side].hand.queue = list(forced.queue)
    battle.sides[side].hand.cooldown_ms = forced.cooldown_ms
    return bridge, battle, decks_of(name)[side]


def advance(battle, count):
    """``Battle.step``'s first argument is dt, not a step count.

    ``continue_after_end`` matches ``Bridge.step``: the battle places twenty
    bodies the bridge does not, and since the engine's movement changes
    (3abdf64/aa80902) scripted_ladder side 1's army ends the battle by tick
    342.  A plain ``step`` then stops the clock and the hand cooldown, which
    compared a frozen engine hand against a running bridge hand (0 != 750).
    """
    for _ in range(count):
        battle.step(continue_after_end=True)


def deploy_point(side, play_index):
    """Twenty well-separated, legal points: ten columns by two own-side rows."""
    column, row = play_index % 10, play_index // 10
    x = 1000 + 1600 * column
    y = (14500 - 2000 * row) if side == 0 else (17500 + 2000 * row)
    return x, y


class FrameZeroHandTest(unittest.TestCase):
    """set_hand then get_hand: all six frame-0 hands round-trip exactly."""

    def test_each_recording_frame_zero_hand_round_trips(self):
        for name in RECORDINGS:
            bridge = B.Bridge(decks=decks_of(name),
                              levels=(LEVELS[name], LEVELS[name]),
                              king_levels=(LEVELS[name], LEVELS[name]),
                              seed=scenario(name)["rndSeed"])
            for side in SIDES:
                key = (name, side)
                with self.subTest(recording=name, side=side):
                    self.assertEqual(frame_cards(name, side, "hand"),
                                     FRAME_ZERO_HANDS[key])
                    self.assertTrue(bridge.set_hand(side, list(FRAME_ZERO_HANDS[key])))
                    self.assertEqual(tuple(bridge.get_hand(side)), FRAME_ZERO_HANDS[key])
                    self.assertEqual(tuple(bridge.observation()["hands"][side]),
                                     FRAME_ZERO_HANDS[key])
                    # set_hand does not change the deck or consume randomness.
                    self.assertEqual(tuple(card.name for card in
                                           bridge.battle.sides[side].deck),
                                     decks_of(name)[side])
                    self.assertEqual(sorted(bridge.get_hand(side) + bridge.get_queue(side)),
                                     sorted(decks_of(name)[side]))

    def test_the_queue_preview_keeps_the_recorded_dealt_order(self):
        """bridge-tools G1: forcing the dealt hand keeps the dealt queue.

        Before the fix ``set_hand`` rebuilt the queue in deck-index order, so
        all six previews differed from frame 0 (e.g. knight side 0 previewed
        Giant, Minions, Musketeer, Fireball).
        """
        for name in RECORDINGS:
            bridge = new_bridge(name)
            for side in SIDES:
                key = (name, side)
                with self.subTest(recording=name, side=side):
                    self.assertEqual(frame_cards(name, side, "queue"),
                                     FRAME_ZERO_QUEUES[key])
                    self.assertTrue(bridge.set_hand(side, list(FRAME_ZERO_HANDS[key])))
                    self.assertEqual(tuple(bridge.get_queue(side)),
                                     FRAME_ZERO_QUEUES[key])

    def test_a_reordered_hand_keeps_the_queue_and_queues_the_displaced_card(self):
        """Forcing a queued card into the hand removes it from the queue in
        place; the slot card it displaced goes to the back, as a play would."""
        bridge = new_bridge("knight")
        hand = list(FRAME_ZERO_HANDS[("knight", 0)])
        queue = list(FRAME_ZERO_QUEUES[("knight", 0)])
        forced = [hand[0], hand[1], queue[2], hand[3]]
        self.assertTrue(bridge.set_hand(0, forced))
        self.assertEqual(bridge.get_hand(0), forced)
        self.assertEqual(bridge.get_queue(0),
                         [queue[0], queue[1], queue[3], hand[2]])

    def test_the_preview_front_is_what_the_next_refill_draws(self):
        for name in RECORDINGS:
            for side in SIDES:
                bridge = new_bridge(name, side)
                expected = FRAME_ZERO_QUEUES[(name, side)][0]
                played = bridge.get_hand(side)[0]
                with self.subTest(recording=name, side=side):
                    self.assertTrue(bridge.note_played_card(side, played))
                    bridge.step()  # cooldown is idle, so the preview refills now
                    self.assertEqual(bridge.get_hand(side)[0], expected)


class ForcedHandRefusalTest(unittest.TestCase):
    """Duplicates and unknown cards are refused without touching state."""

    def test_duplicate_cards_are_refused_unchanged(self):
        for name in RECORDINGS:
            for side in SIDES:
                bridge = new_bridge(name)
                hand = list(bridge.get_hand(side))
                before = fingerprint(bridge, side)
                wanted = [hand[0], hand[0], hand[2], hand[3]]
                with self.subTest(recording=name, side=side):
                    self.assertFalse(bridge.set_hand(side, wanted))
                    self.assertEqual(fingerprint(bridge, side), before)

    def test_cards_outside_the_deck_are_refused_unchanged(self):
        for name in RECORDINGS:
            for side in SIDES:
                deck = decks_of(name)[side]
                self.assertNotIn("HogRider", deck)
                bridge = new_bridge(name)
                hand = list(bridge.get_hand(side))
                before = fingerprint(bridge, side)
                for unknown in ("HogRider", "NotACard"):
                    wanted = [hand[0], hand[1], hand[2], unknown]
                    with self.subTest(recording=name, side=side, card=unknown):
                        self.assertFalse(bridge.set_hand(side, wanted))
                        self.assertEqual(fingerprint(bridge, side), before)

    def test_an_unknown_numeric_id_is_a_loud_refusal(self):
        for name in RECORDINGS:
            for side in SIDES:
                bridge = new_bridge(name)
                hand = list(bridge.get_hand(side))
                before = fingerprint(bridge, side)
                with self.subTest(recording=name, side=side):
                    with self.assertRaises(KeyError):
                        bridge.set_hand(side, [99999999, hand[1], hand[2], hand[3]])
                    self.assertEqual(fingerprint(bridge, side), before)

    def test_a_hand_must_be_four_cards(self):
        for name in RECORDINGS:
            for side in SIDES:
                bridge = new_bridge(name)
                hand = list(bridge.get_hand(side))
                before = fingerprint(bridge, side)
                with self.subTest(recording=name, side=side):
                    for wrong in (hand[:3], hand + [hand[0]]):
                        with self.assertRaises(ValueError):
                            bridge.set_hand(side, wrong)
                        self.assertEqual(fingerprint(bridge, side), before)


class NotePlayedCardTest(unittest.TestCase):
    """note_played_card against Battle.play_card, from identical state."""

    def test_twenty_plays_match_play_card_for_every_recording_and_side(self):
        for name in RECORDINGS:
            for side in SIDES:
                key = (name, side)
                bridge, battle, deck = hand_pair(name, side)
                rows = []
                with self.subTest(recording=name, side=side):
                    for play_index in range(20):
                        # Keep the two elixir pools equal so neither path is
                        # refused for affordability; the hand is what is measured.
                        bridge.battle.sides[side].elixir = 100000
                        battle.sides[side].elixir = 100000
                        card = bridge.get_hand(side)[0]
                        x, y = deploy_point(side, play_index)
                        self.assertTrue(bridge.note_played_card(side, card),
                                        "note_played_card refused %r" % (card,))
                        self.assertTrue(battle.play_card(side, card, x, y),
                                        "play_card refused %r at %r" % (card, (x, y)))

                        immediate = hand_state(bridge, battle, side, deck)
                        self.assertEqual(immediate[0], immediate[3])
                        self.assertEqual(immediate[1], immediate[4])
                        self.assertEqual(immediate[2], immediate[5])

                        bridge.step(21)
                        advance(battle, 21)
                        after = hand_state(bridge, battle, side, deck)
                        self.assertEqual(after[0], after[3])
                        self.assertEqual(after[1], after[4])
                        self.assertEqual(after[2], after[5])
                        self.assertEqual(bridge.battle.tick, battle.tick)
                        rows.append((play_index, card, after[0], after[1], after[2]))

                    digest = hashlib.sha256(repr(rows).encode("utf-8")).hexdigest()
                    self.assertEqual(digest, CYCLE_DIGESTS[key])
                    self.assertEqual(len(rows), 20)

    def test_a_recorded_knight_play_matches_at_its_own_tick(self):
        bridge, battle, deck = hand_pair("knight", 0)
        bridge.step(KNIGHT_PLAY_TICK)
        advance(battle, KNIGHT_PLAY_TICK)
        self.assertEqual(bridge.battle.tick, KNIGHT_PLAY_TICK)
        self.assertEqual(battle.tick, KNIGHT_PLAY_TICK)
        card = bridge.get_hand(0)[KNIGHT_PLAY_SLOT]
        self.assertEqual(card, "Knight")

        self.assertTrue(bridge.note_played_card(0, card))
        self.assertTrue(battle.play_card(0, card, 3499, 14500))

        # Immediately after the play: the same empty slot and five-card queue.
        immediate = hand_state(bridge, battle, 0, deck)
        self.assertEqual(immediate[0], ["Arrows", "Archer", None, "Goblins"])
        self.assertEqual(immediate[1], ["Musketeer", "Minions", "Giant",
                                        "Fireball", "Knight"])
        self.assertEqual(immediate[0], immediate[3])
        self.assertEqual(immediate[1], immediate[4])
        self.assertEqual(immediate[2], immediate[5])

        bridge.step()
        advance(battle, 1)
        after = hand_state(bridge, battle, 0, deck)
        self.assertEqual(after[0], ["Arrows", "Archer", "Musketeer", "Goblins"])
        self.assertEqual(after[1], ["Minions", "Giant", "Fireball", "Knight"])
        self.assertEqual(after[2], 1000)
        # The bridge and the engine agree at the same card and tick.
        self.assertEqual(after[0], after[3])
        self.assertEqual(after[1], after[4])
        self.assertEqual(after[2], after[5])

        # The forced hand kept the dealt queue (bridge-tools G1), so the refill
        # draws the recording's preview (Musketeer) and frame 221 matches in
        # full.  Before G1 the deck-order queue previewed Giant instead.
        frame = frames("knight")[221]["sides"][0]
        recorded_hand = tuple(deck[index] for index in frame["hand"])
        recorded_queue = tuple(deck[index] for index in frame["queue"])
        self.assertEqual(recorded_hand, KNIGHT_FRAME_221_HAND)
        self.assertEqual(recorded_queue, KNIGHT_FRAME_221_QUEUE)
        self.assertEqual(tuple(after[0]), recorded_hand)
        self.assertEqual(tuple(after[1]), recorded_queue)

    def test_playing_a_card_that_is_only_queued_is_refused(self):
        """note_played_card refuses a queued card, as play_card does.

        bridge-tools G5.  This used to be a pinned gap: the method found the
        card in the deck, called ``side.play`` (whose ``remove_from_hand(-1)``
        did nothing), spent the elixir and returned True without cycling.
        """
        bridge, battle, _deck = hand_pair("knight", 0)
        queued = FRAME_ZERO_QUEUES[("knight", 0)][0]
        self.assertNotIn(queued, bridge.get_hand(0))
        self.assertIn(queued, bridge.get_queue(0))
        before = fingerprint(bridge, 0)
        elixir_before = bridge.battle.sides[0].elixir
        spent_before = bridge.battle.sides[0].spent

        self.assertFalse(bridge.note_played_card(0, queued))
        self.assertEqual(fingerprint(bridge, 0), before)
        self.assertEqual(bridge.battle.sides[0].elixir, elixir_before)
        self.assertEqual(bridge.battle.sides[0].spent, spent_before)
        self.assertFalse(battle.play_card(0, queued, 3499, 14500))

    def test_note_played_card_refuses_a_card_outside_the_deck(self):
        bridge = new_bridge("knight", 0)
        before = fingerprint(bridge, 0)
        with self.assertRaises(KeyError):
            bridge.note_played_card(0, "HogRider")
        self.assertEqual(fingerprint(bridge, 0), before)


if __name__ == "__main__":
    unittest.main()
