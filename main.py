"""
A katamari damaci inspired game. Player and mobs start at level 1. They consume other players on contact, if their level is higher.

TODO:

- How are players differentiated from mobs? Simple color or other terminal feature?
- Do players and mobs start at level 1?
  -> Players start at level 2. Mobs randomly start at level 1, 2, or 3.

GOALS:

- [x] Ncurses application
- [x] Player moving on map
"""

import curses

from curses import wrapper, window
from dataclasses import dataclass, field


class Quit(Exception):
    pass


@dataclass
class Position:
    x: int
    y: int


@dataclass
class Player:
    level: int = 1  # bound [1, 9]
    position: Position = field(default_factory=lambda: Position(0, 0))


@dataclass
class World:
    player: Player
    bounds: Position

    mobs: list[Player] = field(default_factory=list)


@dataclass
class Action: ...


def update(stdscr: window, world: World) -> None:
    # NOTE: blocking, can be made unblocking with nodelay() or halfdelay()
    key = stdscr.getkey()

    # TODO movement, quit
    match key:
        case "s":
            world.player.position.y += 1
        case "w":
            world.player.position.y -= 1
        case "a":
            world.player.position.x -= 1
        case "d":
            world.player.position.x += 1

        case curses.KEY_DOWN:
            world.player.position.y += 1
        case curses.KEY_UP:
            world.player.position.y -= 1
        case curses.KEY_LEFT:
            world.player.position.x -= 1
        case curses.KEY_RIGHT:
            world.player.position.x += 1

        case "q":
            raise Quit()


def render(stdscr: window, world: World) -> None:

    # map
    for y in range(world.bounds.y):
        for x in range(world.bounds.x):
            stdscr.addstr(0, 0, "-")

    # player
    stdscr.addstr(
        world.player.position.y, world.player.position.x, str(world.player.level)
    )

    stdscr.refresh()


def main(stdscr: window):
    # init
    player = Player()
    bounds = Position(100, 100)
    world = World(player=player, bounds=bounds)

    # clear screen
    stdscr.clear()

    try:
        while True:
            render(stdscr, world)
            update(stdscr, world)
    except Quit:
        pass


if __name__ == "__main__":
    wrapper(main)
