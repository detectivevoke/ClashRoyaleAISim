# Ported from crforge core/src/main/java/org/crforge/core/battle/deploy/InitialDelay.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""When the index-th unit of a played card starts: deploying now, or waiting first.

The card's children are all created on the play tick. ``select`` decides, per
child, whether it begins DEPLOYING immediately or sits in WAITING_TO_DEPLOY for
``wait_ms`` first:

* a listed character waits its entry of the card's delay list, before any other
  rule;
* every unit of a card whose first unit is a building waits the card's stagger;
* any later unit of the first group waits its index times the stagger;
* a unit of the second group waits the second stagger times its place in that
  group, counted from one;
* every other unit starts deploying at once.

Recorded evidence: ``scripted_ladder`` has three ``Minions`` at the play tick,
two of them in state 11 (WAITING) with 100 ms and 200 ms left, where the old
engine created them one and two ticks late instead.
"""

WAITING = 11
DEPLOYING = 4

NO_DEPLOY = (-1, -1)


def select(index, primary_count, deploy_time_ms, summon_delay_ms,
           secondary_delay_ms, first_unit_is_building, list_delay_ms):
    """``(state, wait_ms)`` for one unit of a card, in crforge's rule order."""
    if deploy_time_ms < 1:
        return NO_DEPLOY
    if list_delay_ms >= 1:
        return WAITING, list_delay_ms
    if summon_delay_ms >= 1 and first_unit_is_building:
        return WAITING, summon_delay_ms
    if index != 0 and summon_delay_ms >= 1:
        return WAITING, summon_delay_ms * index
    if secondary_delay_ms >= 1 and index >= primary_count:
        return WAITING, secondary_delay_ms * (index - primary_count + 1)
    return DEPLOYING, -1
