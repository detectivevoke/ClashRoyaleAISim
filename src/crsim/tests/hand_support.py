"""Test support: put a card into a hand slot, whether or not the side's deck holds it.

Tests used to write ``hand.slots[n] = battle._deck_index(side, card)``. For a card outside
the deck that index is -1, the EMPTY sentinel, and the engine played the foreign card only
because ``Hand.slot_of(-1)`` matched the empty slot (fuzz F7, docs/FUZZ.md), charging and
cycling ``deck[-1]``. ``can_play`` now refuses -1, so a test that needs a card outside the
deck adds it to the deck as a ninth (tenth...) entry first, which is what those tests meant.
"""

from crsim.battle import COST, MatchCard, all_card_cost


def deck_index_for(battle, side, card):
    """The deck index of ``card`` for ``side``, appending it to the deck when absent."""
    index = battle._deck_index(side, card)
    if index >= 0:
        return index
    state = battle.sides[side]
    state.deck.append(MatchCard(card, COST.get(card, all_card_cost(card))))
    state.slot_flags.append(0)
    state.evolution_counts.append(0)
    return len(state.deck) - 1


def force_card(battle, side, card, slot=0):
    """Put ``card`` in ``side``'s hand ``slot`` (appending it to the deck when absent)."""
    index = deck_index_for(battle, side, card)
    battle.sides[side].hand.slots[slot] = index
    return index
