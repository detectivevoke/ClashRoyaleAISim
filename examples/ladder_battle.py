"""Run one ladder battle between two simple bots and print the result.

    python examples/ladder_battle.py                    # full match, about 10 s
    python examples/ladder_battle.py --seed 3 --max-ticks 600

Each bot, every 2 seconds, plays the first affordable card in its hand at one of
the two bridges. That is enough to show the whole match loop: decks, elixir,
the hand cycle, ``play_card``, ``step`` and the end-of-match result.
"""

import argparse
import random

import _path  # noqa: F401  (puts src/ on sys.path)

from crsim.battle import Battle, HOG_CYCLE_2_8, TICK_MS

# Any card the shipped tables know can go in a deck: row names ("Knight"),
# client display names ("Mini P.E.K.K.A") and numeric ids all resolve.
GIANT_BEATDOWN = ("Giant", "Musketeer", "MiniPekka", "Minions",
                  "Arrows", "Zap", "Valkyrie", "Fireball")

BRIDGE_X = (3500, 14500)  # left and right bridge columns, game units


def hand_names(battle, side):
    """The four card names in a side's hand (an empty slot is skipped)."""
    deck = battle.sides[side].deck
    return [deck[index].name for index in battle.sides[side].hand.slots if index >= 0]


def bot_turn(battle, side, rng):
    """Play the first affordable hand card at a random bridge, just on our side."""
    y = 14000 if side == 0 else 18000
    for card in hand_names(battle, side):
        if battle.play_card(side, card, rng.choice(BRIDGE_X), y):
            return card
    return None


def run(seed=1, max_ticks=None, decks=(HOG_CYCLE_2_8, GIANT_BEATDOWN), verbose=True):
    battle = Battle(decks=decks, seed=seed, levels=(11, 11))
    rng = random.Random(seed)
    plays = [0, 0]
    while not battle.game_over and (max_ticks is None or battle.tick < max_ticks):
        if battle.tick % 40 == 0:
            for side in (0, 1):
                if bot_turn(battle, side, rng):
                    plays[side] += 1
        battle.step()

    result = {
        "ticks": battle.tick,
        "seconds": battle.tick * TICK_MS / 1000,
        "game_over": battle.game_over,
        "winner": battle.winner,          # 0, 1, or None (draw / not over)
        "crowns": (battle.crowns(0), battle.crowns(1)),
        "plays": tuple(plays),
        "elixir": (battle.whole_elixir(0), battle.whole_elixir(1)),
    }
    if verbose:
        print("decks: blue=%s" % ", ".join(decks[0]))
        print("       red =%s" % ", ".join(decks[1]))
        print("ticks=%(ticks)d (%(seconds).1f s of game time) game_over=%(game_over)s" % result)
        print("crowns blue:red = %d:%d  plays=%s  elixir=%s"
              % (result["crowns"] + (result["plays"], result["elixir"])))
        if battle.game_over:
            print("winner:", {0: "blue (team 0)", 1: "red (team 1)", None: "draw"}[battle.winner])
        else:
            print("winner: (match still running at --max-ticks)")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--max-ticks", type=int, default=None,
                        help="stop early (a full match is ~3600-5500 ticks)")
    args = parser.parse_args(argv)
    run(seed=args.seed, max_ticks=args.max_ticks)


if __name__ == "__main__":
    main()
