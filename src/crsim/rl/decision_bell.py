"""The last seconds of overtime (``bell``; off at 0). With equal crowns at 5:00 the side whose weakest
tower has less health loses, so near the end elixir and troops stop counting and that comparison is
everything. From a game the player lost 1-0 to a human tester: 12 s before the end its weakest tower was
175 behind, and the Fireball (159 on a tower) and The Log (35) it still played went at troops.

The score turns from the usual one into the tie-breaker's over the last ``FADE`` ticks, as if a lead
of ``SURE`` health were nearly certain to hold, and spells on their towers are among the options.
"""

import math

from crsim.rl import bots as B

END = 6000                         # 5:00
FADE = 400                         # the last 20 s
SURE = 150.0
LANES = (3500.0, 14500.0)


def weight(tick):
    return min(max((tick - (END - FADE)) / FADE, 0.0), 1.0)


def blend(battle, team, value):
    """``value`` (-1 to 1), the usual score of ``battle``, as the end of overtime sees it."""
    w = weight(battle.tick)
    if not w or battle.crowns(0) != battle.crowns(1):
        return value
    weak = [min((u.hp.hit_points for u in battle.units if u.side == side and u.kind in ("princess", "king")
                 and u.hp is not None and not u.dead), default=0) for side in (team, 1 - team)]
    return (1.0 - w) * value + w * 0.95 * math.tanh((weak[0] - weak[1]) / SURE)


def extra_options(options, view):
    """``options`` and, near the end with equal crowns, each spell on each of their princess towers."""
    from crsim.rl.decision import Option, H
    if view.tick < END - FADE - 60 or sum(a for a, _ in view.own_towers[:2]) != sum(a for a, _ in view.enemy_towers[:2]):
        return options
    have, out = {o.action for o in options}, list(options)
    for s in view.playable:
        if not s.info.spell or s.info.troop_spell:
            continue
        key = H.card_key(s.info.row)
        for k, x in enumerate(LANES):
            if view.enemy_towers[k][0]:
                y = 17500.0 if key == "Log" else B.H - 6500.0
                a = int(view.place(s, x, y))
                if a and a not in have:
                    have.add(a)
                    out.append(Option(a, key, s.cost, x, y, "spell", 0.05))
    return out
