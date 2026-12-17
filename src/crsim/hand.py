# Ported from crforge core/src/main/java/org/crforge/core/battle/match/Hand.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""A king's hand: four slots of deck indices, the queue of the rest in the order they come,
and the cooldown before an empty slot is refilled.

A played card leaves its slot for the back of the queue at once. Each step the king's visit
counts the cooldown down by 50 ms; once it has run out, the first empty slot takes the
queue's front and the cooldown restarts at the timeline's next-card cooldown. So the
replacement enters on the step of the play when the cooldown has run out, and a second
empty slot waits a whole cooldown more.
"""

SLOTS = 4

# A slot holding no card.
EMPTY = -1


class Hand:
    """Four slots, the queue, and the refill cooldown."""

    __slots__ = ("slots", "queue", "cooldown_ms")

    def __init__(self):
        self.slots = [EMPTY, EMPTY, EMPTY, EMPTY]
        self.queue = []
        self.cooldown_ms = 0

    def deal(self, order):
        """Deals the opening hand from the deck order: the first four into the slots, the rest queued."""
        self.queue = list(order)
        count = min(len(self.queue), SLOTS)
        for k in range(count):
            self.slots[k] = self.queue.pop(0)

    def slot_of(self, index):
        """The first slot holding a deck index, or -1 when none does."""
        for k in range(SLOTS):
            if self.slots[k] == index:
                return k
        return -1

    def rearrange(self, places, cards):
        """Puts the cards some places of the hand hold in another order.

        A tool that samples what a player cannot see of the other side's hand uses this; a
        battle played as the game plays it never does. ``places`` is 0 to 3 for a slot and
        from 4 for the queue, its front first.
        """
        if len(places) != len(cards):
            raise ValueError("one card a place")
        now = []
        for place in places:
            if place < 0 or place >= SLOTS + len(self.queue):
                raise ValueError("no place %d in %s" % (place, self))
            now.append(self.slots[place] if place < SLOTS else self.queue[place - SLOTS])
        if sorted(now) != sorted(cards):
            raise ValueError("the places hold %s, not %s" % (sorted(now), sorted(cards)))
        for place, card in zip(places, cards):
            if place < SLOTS:
                self.slots[place] = card
            else:
                self.queue[place - SLOTS] = card

    def remove_from_hand(self, slot):
        """Moves a slot's card to the back of the queue and empties the slot, as a play does.

        A slot out of range or already empty changes nothing. Returns the card, or ``EMPTY``
        when nothing moved.
        """
        if slot < 0 or slot >= SLOTS or self.slots[slot] == EMPTY:
            return EMPTY
        card = self.slots[slot]
        self.queue.append(card)
        self.slots[slot] = EMPTY
        return card

    def refill(self, next_card_cooldown_ms):
        """Counts the cooldown down one step and refills the first empty slot once it has run out.

        Returns the slot refilled, or -1 when none was.
        """
        left = self.cooldown_ms - 50
        self.cooldown_ms = max(left, 0)
        if left > 0:
            return -1
        for k in range(SLOTS):
            if self.slots[k] == EMPTY:
                if self.queue:
                    self.slots[k] = self.queue.pop(0)
                self.cooldown_ms = next_card_cooldown_ms
                return k
        return -1

    def __repr__(self):
        return "%s %s cd %d" % (self.slots, self.queue, self.cooldown_ms)
