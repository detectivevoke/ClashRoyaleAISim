"""Render a board snapshot as ASCII art.

    python examples/ascii_board.py
    python examples/ascii_board.py --tick 120

Draws the 18 x 32 tile arena from ``Bridge.snapshot()`` alone (plain JSON-safe
data), so the same renderer works on a snapshot loaded from disk. Team 1 (red)
is at the top, team 0 (blue) at the bottom, like the blue player's screen.

Legend: ``~`` river, ``=`` bridge, ``K``/``P`` King/Princess tower (blue
upper case, red lower case), a unit is the first letter of its card (blue upper,
red lower), ``*`` several units on one tile, ``x`` a destroyed tower.
"""

import argparse

import _path  # noqa: F401  (puts src/ on sys.path)

from crsim.battle import TOWER_POSITIONS
from crsim.bridge import Bridge

COLUMNS, ROWS, TILE = 18, 32, 1000


def render(snapshot):
    grid = [["." for _ in range(COLUMNS)] for _ in range(ROWS)]
    for row in (15, 16):
        for col in range(COLUMNS):
            grid[row][col] = "~"
        for col in (3, 14):  # the bridges, centred on x = 3500 and 14500
            grid[row][col] = "="

    def put(x, y, char):
        col, row = int(x // TILE), int(y // TILE)
        if 0 <= col < COLUMNS and 0 <= row < ROWS:
            here = grid[row][col]
            grid[row][col] = "*" if here.isalpha() and here != char else char

    for key, tower in snapshot["towers"].items():
        team, slot = key.split(":")
        team = int(team)
        x, y = TOWER_POSITIONS[team][slot]
        char = "x" if tower is None else ("K" if slot == "king" else "P")
        put(x, y, char.upper() if team == 0 else char.lower())
    for unit in snapshot["units"]:
        letter = unit["card"][0]
        put(unit["x"], unit["y"], letter.upper() if unit["team"] == 0 else letter.lower())

    lines = ["tick %d  elixir blue %d red %d  crowns blue %d red %d"
             % (snapshot["tick"], snapshot["elixir"][0], snapshot["elixir"][1],
                snapshot["crowns"][0], snapshot["crowns"][1])]
    for row in reversed(range(ROWS)):  # y grows toward red; print red on top
        lines.append("%2d %s" % (row, " ".join(grid[row])))
    lines.append("   " + " ".join(str(col % 10) for col in range(COLUMNS)))
    for unit in snapshot["units"]:
        lines.append("  %s %-12s hp %4d/%-4d at tile (%.1f, %.1f)"
                     % ("blue" if unit["team"] == 0 else "red ", unit["card"], unit["hp"],
                        unit["max"], unit["x"] / TILE, unit["y"] / TILE))
    return "\n".join(lines)


def run(tick=100, verbose=True):
    bridge = Bridge(seed=5)
    bridge.inject(0, "Knight", 3500, 12000)
    bridge.inject(0, "Musketeer", 9000, 6000)
    bridge.inject(1, "HogRider", 14500, 20000)
    bridge.inject(1, "Valkyrie", 4000, 21000)
    bridge.step(tick)
    text = render(bridge.snapshot())
    if verbose:
        print(text)
    return text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tick", type=int, default=100, help="ticks to step before drawing")
    args = parser.parse_args(argv)
    run(args.tick)


if __name__ == "__main__":
    main()
