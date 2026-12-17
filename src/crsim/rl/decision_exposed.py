"""What human testers punished in games against the player; each off at 0.

``exposed``  a board is worth less while one spell they hold would take much of it: five Musketeers in
             one game were met by a Rocket that also hit the tower they stood beside. The elixir such a
             spell would gain (troops, and tower damage under the same circle) above ``WORTH`` of its
             cost counts against us, times ``exposed``. Only a spell in the sampled hand, nearly paid for.
``king``     waking a king tower costs its attacker so much elixir (it shoots for the rest of the game),
             and damage to the king alone counts a quarter: the player sent a Fireball at a Princess
             behind a sleeping king and booked the 159 damage as a gain. Both ways, theirs and ours.
``paid``     what they spend on an answer counts as theirs the moment it stands; this share of the elixir
             it cost them counts too. Without it, a Hog that draws a 5 elixir building looks like 5 lost,
             and the player sat on 9 elixir with a Hog in hand (3 Hogs in four minutes).
``runner``   the best play of a win condition is always among the ``breadth`` options of the wide look.
"""

from functools import lru_cache

from crsim.rl import bots as B
from crsim.rl import opponent as O

WORTH = 0.5                        # of its cost: what a spell must gain before we mind
NEARLY = 2.0                       # elixir: a spell they can pay for this soon counts
BIG = 4                            # cost: smaller spells are cheap answers, not punishment
TOWER, QUARTER = 12.0, 0.25


@lru_cache(maxsize=None)
def spell(card):
    """(radius, damage, tower damage, ground only, cost) of a big damage spell, or None."""
    from crsim.rl import decision_prompts as DP
    info = O.card(card)
    if not info.spell or not info.damage_spell or info.cost < BIG:
        return None
    row = DP.SPELLS.get(card)
    if not row:
        return None
    hit = DP._spell_damage(card) * max(int(row.get("waves") or 1), 1)
    cut = row.get("crown_tower_damage_percent") or 0
    return (info.radius, hit, hit * (100 + cut) / 100.0, info.ground_only, info.cost) if hit > 0 else None


def exposure(battle, team, model):
    """Elixir that their best spell would gain now beyond ``WORTH`` of its cost, 0 if none."""
    spells = [s for s in (spell(c) for c in set(getattr(model, "hand", ()) or ()))
              if s and s[4] <= model.elixir + NEARLY]
    if not spells:
        return 0.0
    units, towers = [], []
    for u in battle.units:
        if u.side != team or u.dead or u.hp is None:
            continue
        if u.kind == "princess":
            towers.append((u.entity.x, u.entity.y, u.hp.maximum))
        elif u.kind != "king":
            units.append((u.entity.x, u.entity.y, B.unit_value(u.card) / max(u.hp.maximum, 1), u.hp.hit_points,
                          O.card(u.card).air))
    worst = 0.0
    for radius, hit, at_tower, ground, cost in spells:
        r2, wide2 = radius ** 2, (radius + 1500.0) ** 2
        for x, y, *_ in units:
            gain = sum(w * min(hp, hit) for a, b, w, hp, air in units
                       if (a - x) ** 2 + (b - y) ** 2 <= r2 and not (air and ground))
            # The circle can be moved a little towards a tower and still hold the troop.
            if any((a - x) ** 2 + (b - y) ** 2 <= wide2 for a, b, _ in towers):
                gain += TOWER * at_tower / towers[0][2]
            worst = max(worst, gain - WORTH * cost)
    return worst


def _king(battle, side):
    """(asleep, share of its health) of a king tower."""
    k = battle.find_king(side)
    if k is None or k.hp is None or k.dead:
        return False, 0.0
    return bool(k.hold_fire and k.activation_delay_ms < 0), k.hp.hit_points / max(k.hp.maximum, 1)


def note(base, battle, cfg):
    """Put what ``worth`` needs into the state that leaves are compared with."""
    if cfg is not None and (cfg.exposed or cfg.king or cfg.paid):
        base["care"] = cfg.paid, cfg.exposed, cfg.king, (_king(battle, 0), _king(battle, 1)), tuple(battle.crowns_lost)


def worth(battle, team, base, model):
    """Elixir to add to the value of a leaf."""
    paid, exposed, price, kings, lost = base["care"]
    v = -exposed * exposure(battle, team, model) if exposed and model is not None else 0.0
    if paid and model is not None:
        v -= paid * (model.elixir - getattr(model, "started", model.elixir))
    if price:
        for side, sign in ((1 - team, -1.0), (team, 1.0)):      # waking theirs costs us, ours them
            (slept, had), (sleeps, has) = kings[side], _king(battle, side)
            if battle.crowns_lost[side] == lost[side]:
                v += sign * (price if slept and not sleeps else 0.0)
                v += sign * TOWER * (1.0 - QUARTER) * max(had - has, 0.0)
    return v
