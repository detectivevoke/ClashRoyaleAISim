# Ported from crforge core/src/main/java/org/crforge/core/battle/match/MatchSide.java
# and MatchCard.java, EvolutionItem.java, MirrorItem.java, VariantItem.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""One player of a match, as its king carries it: the elixir, in ten-thousandths, the deck
and the hand.

Each step the king's visit first refills the hand and then regenerates the elixir: the step
is ``MAX_MANA * 500000 / ElixirFullBarMS``, truncated - 178 at 1x, 357 at 2x, 537 at 3x -
held to ``[0, MAX_MANA * 10000]``; what goes above the cap is counted as wasted. While a
play's production stop runs, the elixir waits and the stop loses 50 ms instead. A play is
checked against the whole elixir, the truncated quotient by 10000, and takes its cost times
10000, never more than there is.

The king keeps the last card played, which a play of any card but the Mirror replaces, and a
copy of it its visit makes after the regeneration. The copy is the card a Mirror repeats, so
a Mirror after a Mirror repeats the same card again. A variant card's play keeps the variant
card.

Each deck card comes with its slot flags: bit 0 for the deck's evolution slot, bit 1 for its
hero slot. The king keeps one count per deck index, 0 at the battle's start. A play of an
evolution slot's card resets its count after an evolved or hero play, and otherwise adds one
while the count is below its evolved row's DarkElixirCost. A play's item is evolved once the
count has reached that cost.
"""

from ._cext import side_visit as _c_side_visit
from .hand import Hand

# The elixir's scale: ten thousand to a whole elixir.
SCALE = 10000

# The slot flag of a card in the deck's evolution slot.
EVOLUTION_SLOT = 1

# The slot flag of a card in the deck's hero slot.
HERO_SLOT = 2


class MatchCard:
    """What the match reads of a card in a player's deck."""

    # The basic form: the card as it is.
    BASIC_FORM = 0
    # The evolved form, which an evolution slot's card is played as once its count is reached.
    EVO_FORM = 1
    # The hero form, which a hero slot's card is played as.
    HERO_FORM = 2

    __slots__ = (
        "name",
        "cost",
        "force_to_starting_hand",
        "omit_from_starting_hand",
        "elixir_production_stop_time_ms",
        "mirror",
        "variant",
        "mirror_uses_root_spell",
        "dark_elixir_cost",
        "form",
        "evolved_spells",
    )

    def __init__(self, name, cost, force_to_starting_hand=False, omit_from_starting_hand=False,
                 elixir_production_stop_time_ms=0, mirror=False, variant=None,
                 mirror_uses_root_spell=True, dark_elixir_cost=0, form=0, evolved_spells=()):
        self.name = name
        self.cost = cost
        self.force_to_starting_hand = force_to_starting_hand
        self.omit_from_starting_hand = omit_from_starting_hand
        self.elixir_production_stop_time_ms = elixir_production_stop_time_ms
        self.mirror = mirror
        self.variant = variant
        self.mirror_uses_root_spell = mirror_uses_root_spell
        self.dark_elixir_cost = dark_elixir_cost
        self.form = form
        self.evolved_spells = tuple(evolved_spells)

    def form_row(self, kind):
        """The row the card is played as in a form: the first row of its list in that form,
        else the card itself, which it is for the basic form too."""
        if kind == self.BASIC_FORM:
            return self
        for row in self.evolved_spells:
            if row.form == kind:
                return row
        return self

    def __repr__(self):
        return "MatchCard(%r, cost=%d)" % (self.name, self.cost)


class EvolutionItem:
    """The card item a play of a deck card carries."""

    __slots__ = ("index", "field", "spell", "cost", "count")

    def __init__(self, index, field, spell, cost, count):
        self.index = index
        self.field = field
        self.spell = spell
        self.cost = cost
        self.count = count


# The evolution field of an evolved play.
EVOLVED = 1
# The evolution field of a hero-slot play.
HERO = 2


class VariantItem:
    """The card item a variant card's play carries."""

    __slots__ = ("index", "option", "spell", "cost", "elixir_production_stop_time_ms")

    def __init__(self, index, option, spell, cost, elixir_production_stop_time_ms):
        self.index = index
        self.option = option
        self.spell = spell
        self.cost = cost
        self.elixir_production_stop_time_ms = elixir_production_stop_time_ms


class MirrorItem:
    """The card item a Mirror play carries."""

    __slots__ = ("index", "repeats", "mirror_level_field", "level_field", "cost", "field", "count")

    def __init__(self, index, repeats, mirror_level_field, level_field, cost, field, count):
        self.index = index
        self.repeats = repeats
        self.mirror_level_field = mirror_level_field
        self.level_field = level_field
        self.cost = cost
        self.field = field
        self.count = count


class MatchSide:
    """One player of a match: elixir, deck, hand and the evolution counts."""

    __slots__ = (
        "deck",
        "hand",
        "elixir",
        "production_stop_ms",
        "spent",
        "wasted",
        "earned",
        "deploy_counter",
        "last_played",
        "last_played_field",
        "last_played_option",
        "last_played_copy",
        "last_played_copy_field",
        "last_played_copy_option",
        "slot_flags",
        "evolution_counts",
    )

    def __init__(self, deck, starting_elixir, slot_flags=None):
        if slot_flags is None:
            slot_flags = [0] * len(deck)
        if len(slot_flags) != len(deck):
            raise ValueError("a deck's slot flags are one for each card")
        self.deck = list(deck)
        self.hand = Hand()
        self.elixir = starting_elixir * SCALE
        self.production_stop_ms = 0
        self.spent = 0
        self.wasted = 0
        # Elixir paid in other than by the regeneration: a collector's pump, a
        # ManaOnDeath, an Elixir Golem kill, an ability refund (gain). With it the
        # ledger closes: elixir + spent + wasted == start + regeneration + earned.
        self.earned = 0
        self.deploy_counter = 0
        self.last_played = None
        self.last_played_field = 0
        self.last_played_option = -1
        self.last_played_copy = None
        self.last_played_copy_field = 0
        self.last_played_copy_option = -1
        self.slot_flags = list(slot_flags)
        self.evolution_counts = [0] * len(deck)

    # -- deck queries -------------------------------------------------------

    def evolution_count(self, index):
        """The king's count for a deck index."""
        return self.evolution_counts[index]

    def item(self, index):
        """The item a play of a deck card carries now."""
        card = self.deck[index]
        if self._evolved(index):
            field = EVOLVED
        else:
            field = HERO if (self.slot_flags[index] & HERO_SLOT) != 0 else 0
        spell = card.form_row(field)
        return EvolutionItem(index, field, spell, spell.cost, self.evolution_counts[index])

    def _evolved(self, index):
        """Whether a play of the card at a deck index is evolved."""
        card = self.deck[index]
        evolved = card.form_row(MatchCard.EVO_FORM)
        if evolved is card:
            return False
        need = evolved.dark_elixir_cost
        return need > 0 and self.evolution_counts[index] >= need

    def deck_cards(self):
        """The deck, by index."""
        return self.deck

    def whole_elixir(self):
        """The whole elixir a play is checked against: the elixir over 10000, truncated."""
        # Java integer division truncates toward zero; elixir is never negative here.
        return int(self.elixir / SCALE)

    # -- the king's step ----------------------------------------------------

    def visit(self, timeline, max_mana):
        """The king's visit: the hand refill, then the regeneration, then the copy of the last card.

        Returns the slot the refill filled, or -1.
        """
        if _c_side_visit is not None and _c_side_visit(self, timeline.full_bar_ms, max_mana):
            return -1
        refilled = self.hand.refill(timeline.next_card_cooldown_ms)
        self._regenerate(timeline.full_bar_ms, max_mana)
        self.last_played_copy = self.last_played
        self.last_played_copy_field = self.last_played_field
        self.last_played_copy_option = self.last_played_option
        return refilled

    def _regenerate(self, full_bar_ms, max_mana):
        if full_bar_ms == 0:
            return
        if self.production_stop_ms >= 1:
            self.production_stop_ms = max(self.production_stop_ms, 50) - 50
            return
        step = max_mana * 500000 // full_bar_ms
        if step < 1:
            return
        self.add(step, max_mana)

    def gain(self, amount, max_mana):
        """Adds elixir that is not the regeneration (a collector, a death payout, an
        ability refund) and counts it as earned; the excess over the cap is wasted."""
        self.earned += amount
        self.add(amount, max_mana)

    def add(self, amount, max_mana):
        """Adds elixir, as the regeneration does; the excess is wasted. Every other
        source goes through gain, so the ledger stays closed."""
        cap = max_mana * SCALE
        over = self.elixir + amount - cap
        if over >= 1:
            self.wasted += over
        total = self.elixir + amount
        self.elixir = min(total, cap) if total > 0 else 0

    # -- plays --------------------------------------------------------------

    def play(self, index):
        """A play of a card from the hand, with the item it carries now."""
        self.play_item(self.item(index))

    def play_item(self, item):
        """A play of a card from the hand, with the given item."""
        index = item.index
        self._play(index, item.cost, item.spell.elixir_production_stop_time_ms)
        self._count(index, item.field)
        self.last_played = self.deck[index]
        self.last_played_field = item.field
        self.last_played_option = -1

    def refused(self, item):
        """A play the match's gates refused at its run: nothing spent or cycled, count moves."""
        self._count(item.index, item.field)

    def play_variant(self, item):
        """A play of a variant card: the picked option's cost and stop, the card cycled and kept.

        Called by card_effects for the Spirit Empress (restored after 5ac752b removed it
        while nothing called it).
        """
        self._play(item.index, item.cost, item.elixir_production_stop_time_ms)
        self.last_played = self.deck[item.index]
        self.last_played_field = 0
        self.last_played_option = item.option

    def play_mirror(self, item):
        """A play of the Mirror: the item's cost, the repeated card's stop, the Mirror cycled."""
        self._play(item.index, item.cost, item.repeats.elixir_production_stop_time_ms)
        self._count(item.index, item.field)

    def spend(self, amount):
        """Takes a cost from the elixir, never more than there is, and counts it as spent."""
        spend = min(amount, self.elixir)
        self.spent += spend
        self.elixir -= spend

    def _play(self, index, cost, production_stop_time_ms):
        spend = min(cost * SCALE, self.elixir) if cost > 0 else 0
        self.spent += spend
        self.elixir -= spend
        if production_stop_time_ms >= 1:
            self.production_stop_ms = production_stop_time_ms
        self.hand.remove_from_hand(self.hand.slot_of(index))
        self.deploy_counter += 1

    def _count(self, index, field):
        """Moves the count of an evolution slot's card for a play with the given field."""
        if (self.slot_flags[index] & EVOLUTION_SLOT) == 0:
            return
        if field != 0:
            self.evolution_counts[index] = 0
        elif self.evolution_counts[index] < self.deck[index].form_row(MatchCard.EVO_FORM).dark_elixir_cost:
            self.evolution_counts[index] += 1
