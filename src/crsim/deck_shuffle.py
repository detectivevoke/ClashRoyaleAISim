# Ported from crforge core/src/main/java/org/crforge/core/battle/match/DeckShuffle.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The order a deck is dealt in at the start of a battle.

The deck's indices are walked from the end: a card that must start in the hand is queued at
once, and one that may not is held back. A generator seeded with one draw of the battle's
random source plus a word of the player's then draws cards at random from the rest until
four are queued; the held cards come back, the last held first; and the rest are drawn to
the end. The opening hand is the first four of that order.

The generator is a variant of the MT19937 Mersenne Twister: its seeding adds the multiplier
itself where the reference adds the word's index, and its twist and tempering shift right
arithmetically. A draw is the tempered word, kept to 31 bits, modulo the bound.
"""

from .fixedmath import i32

WORDS = 624

# Cards drawn before the held-back ones return.
FIRST_DRAWS = 4


class DeckShuffle:
    """The Mersenne-Twister variant a deck's opening order is drawn with."""

    __slots__ = ("words", "index")

    def __init__(self, seed):
        words = [0] * WORDS
        words[0] = i32(seed)
        for i in range(1, WORDS):
            previous = words[i - 1]
            x = i32(previous ^ (previous >> 30))
            words[i] = i32(i32(x * 0x6C078965) + 0x6C078965)
        self.words = words
        self.index = 0

    def next(self, bound):
        """The next draw below a bound; a bound below 1 answers 0 without stepping."""
        if bound < 1:
            return 0
        words = self.words
        if self.index == 0:
            for i in range(WORDS):
                nxt = words[0 if i == WORDS - 1 else i + 1]
                far = words[i + 397 if i < 227 else i - 227]
                y = i32((words[i] & 0x80000000) | (nxt & 0x7FFFFFFE))
                y = i32(far ^ (y >> 1))
                words[i] = i32(y ^ 0x9908B0DF) if (nxt & 1) != 0 else y
        y = words[self.index]
        y = i32(y ^ (y >> 11))
        y = i32(y ^ (i32(y << 7) & 0x9D2C5680))
        y = i32(y ^ (i32(y << 15) & 0xEFC60000))
        y = i32(y ^ (y >> 18))
        y &= 0x7FFFFFFF
        self.index = (self.index + 1) % WORDS
        return y % bound


def order(deck, seed):
    """The deck's battle order.

    ``deck`` is the deck's cards by index; a ``None`` entry is an empty index. ``seed`` is
    the battle's draw plus the player's word.
    """
    rest = [i for i, card in enumerate(deck) if card is not None]
    result = []
    held = []
    for k in range(len(rest) - 1, -1, -1):
        card = deck[rest[k]]
        if card.force_to_starting_hand:
            result.append(rest.pop(k))
        elif card.omit_from_starting_hand:
            held.append(rest.pop(k))
    generator = DeckShuffle(seed)
    while rest and len(result) < FIRST_DRAWS:
        result.append(rest.pop(generator.next(len(rest))))
    for k in range(len(held) - 1, -1, -1):
        rest.append(held.pop(k))
    while rest:
        result.append(rest.pop(generator.next(len(rest))))
    return result
