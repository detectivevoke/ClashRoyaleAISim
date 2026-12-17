"""Stress the fixed-tick battle over many complete matches.

Checks the invariants the visualiser exposed: no unit stays alive at zero hit
points, no unit is frozen in the attacking state far outside its attack range,
and every match reaches a result. Run with:

    python crsim/tests/stress_battle.py [games]
"""

import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from crsim.battle import Battle
from crsim.targeting import RangeTest

COST = {"HogRider": 4, "Knight": 3, "Musketeer": 4, "IceSpirits": 1,
        "Skeleton": 1, "Cannon": 3, "FireballSpell": 4, "LogProjectileRolling": 2}


def run_game(seed, ticks=7000):
    battle = Battle(seed=seed)
    rng = random.Random(seed)
    frozen = {}
    problems = []
    for tick in range(ticks):
        if battle.game_over:
            break
        if tick % 45 == 0:
            for side in (0, 1):
                hand = [slot for slot in battle.sides[side].hand.slots if slot >= 0]
                rng.shuffle(hand)
                for slot in hand:
                    card = battle.sides[side].deck[slot].name
                    if battle.whole_elixir(side) < COST.get(card, 9):
                        continue
                    col = rng.choice((3, 6, 11, 14))
                    x = col * 1000 + 500
                    y = 10000 if side == 0 else 22000
                    if battle.play_card(side, card, x, y):
                        break
        battle.step()
        for unit in battle.units:
            if unit.kind in ("king", "princess") or unit.card == "Cannon":
                continue
            if unit.hp is not None and unit.hp.hit_points <= 0 and not unit.dead:
                problems.append(("alive_at_zero", tick, unit.card, unit.side))
            ref = unit.target.reference
            if (unit.entity.state == 2 and ref is not None
                    and not RangeTest.reference_in_range(unit.target, ref, 25)):
                key = unit.id
                last = frozen.get(key)
                if last is None:
                    frozen[key] = (tick, unit.entity.x, unit.entity.y, ref.x(), ref.y())
                elif tick - last[0] > 250:
                    problems.append(("frozen_attacking", tick, unit.card, unit.side,
                                     unit.entity.x, unit.entity.y, ref.x(), ref.y()))
                    frozen[key] = (tick, unit.entity.x, unit.entity.y, ref.x(), ref.y())
            else:
                frozen.pop(unit.id, None)
    return {
        "seed": seed, "ticks": battle.tick, "over": battle.game_over,
        "winner": battle.winner, "crowns": (battle.crowns(0), battle.crowns(1)),
        "problems": problems,
    }


if __name__ == "__main__":
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    started = time.time()
    results = [run_game(seed) for seed in range(count)]
    bad = [r for r in results if r["problems"] or not r["over"]]
    print("games=%d elapsed=%.2fs bad=%d" % (count, time.time() - started, len(bad)))
    for result in bad[:10]:
        problems = result["problems"]
        print("seed=%d ticks=%d over=%s crowns=%s problems=%d" %
              (result["seed"], result["ticks"], result["over"], result["crowns"],
               len(problems)))
        for problem in problems[:5]:
            print("   ", problem)
    print("finished", len(results) - len(bad), "clean games")
