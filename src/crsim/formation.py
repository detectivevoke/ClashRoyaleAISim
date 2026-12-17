# Ported from crforge core/src/main/java/org/crforge/core/battle/deploy/Formation.java
# @ 1f4243c4aec474199ba83edc329b651686c350c6 (https://github.com/voonhous/crforge)
"""Where the index-th unit of a played card stands relative to the placed point.

One unit stands on the point. Two to six stand on a ring, turned by a
count-specific angle and the first row's angle shift; seven put one on the point
and six on a ring; eight or more spiral out, each at a sixth of the widened radius
given by three times its index modulo 7. A card with two groups interleaves them
around the ring, and a card with a SummonWidth lays its units on a line instead
(Royal Recruits, Royal Hogs). Side 0 reverses the offset's length, and a
formation placed in the reflected lane is mirrored across the width.

All integer arithmetic with the 1024-scaled sine at whole degrees; every division
truncates toward zero. Shared by Battle.play_card and fold_formation so the two
cannot drift apart.
"""

from .fixedmath import div_or_zero, sine1024


def offset(index, primary, secondary, radius, width, side, origin_lane, angle_shift):
    """``(dx, dy)`` of unit ``index`` (Formation.offset; lane sequence on).

    ``primary`` is the first group's size, ``secondary`` the second group's (0 for
    none), ``radius`` the radius CardPlacement chose, ``width`` the card's
    SummonWidth (0 for a ring), ``side`` the playing side (0 is crforge's
    sideFlag 1) and ``origin_lane`` the placed point's lane.
    """
    slots = 2 * max(primary, secondary) if secondary else primary
    special_pair = bool(width) and secondary == 1
    if slots == 1:
        return 0, 0
    shift = angle_shift
    if slots == 7:
        # Formation.java:71-77: the first on the point, six on a ring with no
        # count-specific turn and no lane mirror.
        if index == 0:
            return 0, 0
        index -= 1
        slots = 6
        reflect = False
    else:
        # Formation.java:79-88.
        reflected_lane = 1 if slots in (2, 3) else 2
        reflect = origin_lane == reflected_lane
        shift += {2: 90, 3: 180, 4: 45, 5: 180}.get(slots, 0)
    if slots >= 3 and not width:
        # Formation.java:90-94: radius * 577 / (sine1024(90/primary)*1000/1024).
        denominator = div_or_zero(sine1024(div_or_zero(90, primary)) * 1000, 1024)
        radius = div_or_zero(radius * 577, denominator)
    if slots >= 7:
        # Formation.java:95-98: the spiral, every seventh unit on the point.
        radius = div_or_zero(radius * ((3 * index) % 7), 6)
    if special_pair:
        # Formation.java:100-105: a width with one second unit.
        if index == 0:
            return 0, 0
        return (-width if reflect else width), (-radius if side == 0 else radius)
    if not secondary:
        angle = div_or_zero(360 * index, slots) + shift
        x_angle, y_angle, y_divisor = angle + 180, angle + 90, 1024
    else:
        # Formation.java:113-141: two interleaved groups.
        secondary_phase = div_or_zero(360, slots) // 2
        primary_phase = secondary_phase
        if primary < secondary:
            primary_phase += div_or_zero(180, secondary) // 2
        elif secondary < primary:
            secondary_phase += div_or_zero(180, primary) // 2
        group_shift = 0 if primary == 1 else shift
        if primary == 1 and index == 0:
            primary_phase = 90
        if primary >= 2 and secondary == 1:
            if index < primary:
                primary_phase = 90 // primary
            group_shift = 0
        if index >= primary:
            angle = secondary_phase + group_shift + div_or_zero(360 * (index - primary), slots)
            x_angle, y_angle = angle + 270, angle + 180
        else:
            angle = primary_phase + group_shift + div_or_zero(360 * index, slots)
            x_angle, y_angle = angle + 90, angle
        y_divisor = -1024
    dx = div_or_zero(sine1024(x_angle) * radius, 1024)
    dy = div_or_zero(sine1024(y_angle) * radius, y_divisor)
    if width:
        # Formation.java:144-151: evenly along the width, alternately half the
        # radius ahead and behind; side 0 turns the line round and mirrors it in
        # lane 1.
        dx = div_or_zero(index * width, slots - 1) - div_or_zero(width, 2)
        dy = radius * (index % 2) - div_or_zero(radius, 2)
        if side == 0:
            dx, dy = -dx, -dy
            reflect = origin_lane == 1
    elif side == 0:
        dy = -dy        # Formation.java:152-154
    if reflect:
        dx = -dx        # Formation.java:155-157
    return dx, dy
