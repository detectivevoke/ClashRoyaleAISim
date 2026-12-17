# Ported from crforge core/src/main/java/org/crforge/core/battle/match/Timeline.java
# and BattleTimeline.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""The battle's clock: where the battle stands in its timeline's sections, and which
elixir rate and next-card cooldown apply now.

The game-mode update advances it once a step, to the battle tick, so its time is 50 ms
times that tick. Each advance adds the time since the last to three counters - the
section's, the elixir rate's and the cooldown's - and moves each on to its next entry
while the counter has reached the entry's length, carrying what is left over. A
section moves on into overtime only while the crowns are equal, and never into bonus
time. Every move reloads all three current entries from the indices the timeline holds
at that moment.
"""

# An ordinary section.
from ._cext import clock_advance as _c_clock_advance

NORMAL = 0
# Overtime: entered only while the crowns are equal, and over at the first crown.
OVERTIME = 1
# Bonus time: entered only when something asks for it.
BONUS_TIME = 2


class BattleTimeline:
    """A battle timeline row as the match reads it.

    Lengths are whole seconds, as the row gives them; times are milliseconds.
    """

    def __init__(self, name, starting_elixir, section_lengths, section_types, section_flags,
                 rate_lengths, full_bar_ms, rate_visible, rate_notify, cooldown_lengths,
                 cooldown_ms, event_times):
        self.name = name
        self.starting_elixir = starting_elixir
        self.section_lengths = list(section_lengths)
        self.section_types = list(section_types)
        self.section_flags = list(section_flags)
        self.rate_lengths = list(rate_lengths)
        self.full_bar_ms = list(full_bar_ms)
        self.rate_visible = list(rate_visible)
        self.rate_notify = list(rate_notify)
        self.cooldown_lengths = list(cooldown_lengths)
        self.cooldown_ms = list(cooldown_ms)
        self.event_times = list(event_times)


# The Ladder game mode's timeline, row "Default" of csv_logic/battle_timelines.csv
# (data version 16.635.8): 180 s Normal + 120 s Overtime, starting elixir 6, elixir bars
# of 28000/14000/9300 ms over 120/120/60 s, next-card cooldowns of 1000/500/350 ms.
# The rate lengths are the row's, not the sections': 1x to 120 s, 2x to 240 s and
# 3x from 240 s on. Overtime starts at 180 s without raising the rate (crforge's
# TimelineTest pins 2x at tick 2400 and 3x at tick 4800), and the 300 s
# tiebreaker keeps the 3x rate.
# Starting elixir 6 is the live game's value (docs/REAL_GAME_MECHANICS.md E1): the
# "5" of Wikipedia and the Fandom wiki is the 2016-17 client's globals START_MANA=5,
# replaced by the timeline's StartingElixir (6 in every cr-api-data dump 2020-2023).
# Production runs from tick 0 through the 4500 ms start cooldown, so the first
# deployable moment holds 7.60 elixir (test_timeline_rates.StartingElixirTest).
DEFAULT_TIMELINE = BattleTimeline(
    name="Default",
    starting_elixir=6,
    section_lengths=[180, 120],
    section_types=[NORMAL, OVERTIME],
    section_flags=[],
    rate_lengths=[120, 120, 60],
    full_bar_ms=[28000, 14000, 9300],
    rate_visible=[10, 20, 30],
    rate_notify=[True, True, True],
    cooldown_lengths=[120, 120, 60],
    cooldown_ms=[1000, 500, 350],
    event_times=[],
)


class Timeline:
    def __init__(self, row):
        self.row = row
        self.events = sorted(time * 1000 for time in row.event_times)
        # The tick of the last advance, or -1 before the first.
        self.last_tick = -1
        self.time_ms = 0
        # True on the advance that was the first.
        self.first_advance = False
        # True once the end has frozen the timeline: its counters take no more time.
        self.frozen = False
        # The battle time the freeze kept.
        self.frozen_time_ms = 0
        # Whether the crowns were equal at the last update, which lets a section move into overtime.
        self.crowns_equal = True
        # Forced elixir-rate steps still to take.
        self.forced_rate_steps = 0
        self.section = 0
        self.section_elapsed_ms = 0
        self.section_length_ms = 0
        self.section_type = NORMAL
        self.rate = 0
        self.rate_elapsed_ms = 0
        self.rate_length_ms = 0
        self.full_bar_ms = 0
        self.cooldown = 0
        self.cooldown_elapsed_ms = 0
        self.cooldown_length_ms = 0
        self.next_card_cooldown_ms = 0
        self.events_passed = 0
        self._load(0, 0, 0)

    def _load(self, section, rate, cooldown):
        """Loads the three current entries from the given indices."""
        self.section_length_ms = self.row.section_lengths[section] * 1000
        self.section_type = self.row.section_types[section]
        self.rate_length_ms = self.row.rate_lengths[rate] * 1000
        self.full_bar_ms = self.row.full_bar_ms[rate]
        self.cooldown_length_ms = self.row.cooldown_lengths[cooldown] * 1000
        self.next_card_cooldown_ms = self.row.cooldown_ms[cooldown]

    def set_crowns_equal(self, equal):
        """Sets whether the crowns are equal, which the update does before each advance."""
        self.crowns_equal = equal

    def advance(self, tick):
        """Advances the timeline to a battle tick."""
        if _c_clock_advance is not None and _c_clock_advance(self, tick):
            return
        self.first_advance = False
        if self.last_tick == tick:
            return
        if self.last_tick < 0:
            self.first_advance = True
        ms = tick * 50
        delta = ms - self.time_ms
        self.last_tick = tick
        self.time_ms = ms
        if self.frozen:
            delta = 0
        self._advance_section(delta)
        self._advance_rate(delta)
        self._advance_cooldown(delta)
        while self.events_passed < len(self.events) and self.events[self.events_passed] <= ms:
            self.events_passed += 1

    def _advance_section(self, delta):
        self.section_elapsed_ms += delta
        if self.section_elapsed_ms < self.section_length_ms or self.section_length_ms < 1:
            return
        current = self.section
        last = len(self.row.section_lengths) - 1
        limit = max(current, last)
        while current != limit:
            nxt = self.row.section_types[current + 1]
            if nxt == BONUS_TIME:
                break
            if nxt == OVERTIME and not self.crowns_equal:
                break
            self.section_elapsed_ms -= self.section_length_ms
            self.section = current + 1
            length = self.row.section_lengths[current + 1]
            self._load(current + 1, self.rate, self.cooldown)
            if self.section_elapsed_ms < self.section_length_ms or length <= 0:
                break
            current += 1

    def _advance_rate(self, delta):
        self.rate_elapsed_ms += delta
        if self.rate_elapsed_ms < self.rate_length_ms and self.forced_rate_steps < 1:
            return
        current = self.rate
        while True:
            if self.rate_length_ms <= 0 and self.forced_rate_steps < 1:
                break
            if current >= len(self.row.rate_lengths) - 1:
                break
            self.rate_elapsed_ms -= self.rate_length_ms
            if self.forced_rate_steps > 0:
                # A forced step starts the new rate afresh.
                self.rate_elapsed_ms = 0
                self.forced_rate_steps -= 1
            current += 1
            self.rate = current
            self._load(self.section, current, self.cooldown)
            if self.rate_elapsed_ms < self.rate_length_ms and self.forced_rate_steps <= 0:
                break

    def _advance_cooldown(self, delta):
        self.cooldown_elapsed_ms += delta
        if self.cooldown_elapsed_ms < self.cooldown_length_ms or self.cooldown_length_ms < 1:
            return
        current = self.cooldown
        last = len(self.row.cooldown_lengths) - 1
        limit = max(current, last)
        while current != limit:
            self.cooldown_elapsed_ms -= self.cooldown_length_ms
            self.cooldown = current + 1
            length = self.row.cooldown_lengths[current + 1]
            self._load(self.section, self.rate, current + 1)
            if self.cooldown_elapsed_ms < self.cooldown_length_ms or length <= 0:
                break
            current += 1

    def freeze(self):
        """Freezes the timeline, as the end does: its counters take no more time."""
        if self.frozen:
            return
        self.frozen = True
        self.frozen_time_ms = self.time_ms

    def section_left_ms(self):
        """The time left in the current section, never below 0.

        A section without a length lasts until the match ends and answers 0.
        """
        return max(self.section_length_ms - self.section_elapsed_ms, 0)

    def overtime(self):
        """True in an overtime section."""
        return self.section_type == OVERTIME

    def time_up(self):
        """True when the time is up: the current section has run out and is the last, or the
        next one may not be entered - bonus time, or overtime with the crowns unequal."""
        if self.section_length_ms < 1 or self.section_elapsed_ms < self.section_length_ms:
            return False
        if self.section >= len(self.row.section_lengths) - 1:
            return True
        nxt = self.row.section_types[self.section + 1]
        return nxt == BONUS_TIME or (nxt == OVERTIME and not self.crowns_equal)
