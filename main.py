"""
A katamari damaci inspired game. Player and mobs start at level 1. They consume other players on contact, if their level is higher.

TODO:

- How are players differentiated from mobs? Simple color or other terminal feature?
- Do players and mobs start at level 1?
  -> Players start at level 2. Mobs randomly start at level 1, 2, or 3.

GOALS:

- [x] Ncurses application
- [x] Player moving on map
- [x] Map rendering
- [x] Mobs spawning
- [x] Mobs moving
- [x] Map bounds checking
- [x] Hide cursor (or move to static position at each refresh)
- [x] Mobs interacting
- [x] Halfdelay for movement while player is stationary
- [x] Menu bar with high score, status, num mobs, highest level mob
- [] Loss
- [] Victory
- [] Pause
- [] Automated testing
- [] Improved mob AI

FIXME:

- [] Mobs interacting render in random order on position
- [] Mobs die after an extra movement
"""

import curses
import enum
import random

from abc import ABC, abstractmethod
from curses import wrapper, window
from dataclasses import dataclass, field
from itertools import groupby


class GameStatus(enum.Enum):
    PLAYING = enum.auto()
    VICTORY = enum.auto()
    DEAD = enum.auto()
    PAUSED = enum.auto()


class Action:
    NO_INPUT = object()


class Quit(Exception):
    pass


class System(ABC):
    @abstractmethod
    def tick(self, world: World) -> None: ...


@dataclass
class Vector:
    x: int
    y: int

    def to_tuple(self):
        return (self.x, self.y)


@dataclass(kw_only=True)
class Creature:
    level: int = 1  # bound [1, 9]
    dead: bool = False
    position: Vector = field(default_factory=lambda: Vector(0, 0))
    velocity: Vector = field(default_factory=lambda: Vector(0, 0))


@dataclass(kw_only=True)
class World:
    bounds: Vector

    player: Creature
    mobs: list[Creature] = field(default_factory=list)

    systems: list[System] = field(default_factory=list)
    status: GameStatus = GameStatus.PLAYING


class MobSpawningSystem(System):
    def __init__(self) -> None:
        self.counter = 0

    def tick(self, world: World) -> None:
        # every N ticks, spawn a new mob in a random location
        self.counter += 1

        if self.counter % 5 == 0:
            mob = Creature(
                level=random.randint(1, 3),
                position=Vector(
                    random.randint(0, world.bounds.x - 1),
                    random.randint(0, world.bounds.y - 1),
                ),
                velocity=Vector(random.randint(0, 1), random.randint(0, 1)),
            )
            world.mobs.append(mob)


class MobDespawningSystem(System):
    def tick(self, world: World) -> None:
        world.mobs = [mob for mob in world.mobs if not mob.dead]


class MovementSystem(System):
    def tick(self, world: World) -> None:
        for entity in [world.player] + world.mobs:
            entity.position.x += entity.velocity.x
            entity.position.y += entity.velocity.y

            if entity.position.x >= world.bounds.x:
                entity.position.x = 0
            elif entity.position.x < 0:
                entity.position.x = world.bounds.x - 1

            if entity.position.y >= world.bounds.y:
                entity.position.y = 0
            elif entity.position.y < 0:
                entity.position.y = world.bounds.y - 1


class InteractionSystem(System):
    def tick(self, world: World) -> None:
        creatures = [world.player] + world.mobs

        # group creatures on same location
        keyfunc = lambda c: c.position.to_tuple()
        creatures = sorted(creatures, key=keyfunc)

        for _, group in groupby(creatures, key=keyfunc):
            interacting_creatures = list(group)

            if len(interacting_creatures) == 1:
                continue

            highest_level_creature = max(interacting_creatures, key=lambda c: c.level)
            num_with_highest_level = sum(
                c.level == highest_level_creature.level for c in interacting_creatures
            )

            if num_with_highest_level > 1:
                # creatures rebound and are sent in a random direction
                for creature in interacting_creatures:
                    creature.velocity = Vector(
                        random.randint(0, 1), random.randint(0, 1)
                    )
            else:
                # create with highest level consumes others
                for creature in interacting_creatures:
                    if creature is not highest_level_creature:
                        creature.dead = True
                        highest_level_creature.level += creature.level


def process_action(stdscr: window, world: World) -> None:
    # NOTE: blocking, can be made unblocking with nodelay() or halfdelay()
    try:
        key = stdscr.getkey()
    except curses.error:
        # no input yet
        key = Action.NO_INPUT

    match key:
        case Action.NO_INPUT:
            world.player.velocity = Vector(0, 0)
        case "s":
            world.player.velocity = Vector(0, 1)
        case "w":
            world.player.velocity = Vector(0, -1)
        case "a":
            world.player.velocity = Vector(-1, 0)
        case "d":
            world.player.velocity = Vector(1, 0)

        case "q":
            raise Quit()


def tick(world: World) -> None:
    for system in world.systems:
        system.tick(world)


def update(stdscr: window, world: World) -> None:
    process_action(stdscr, world)
    tick(world)


def render(stdscr: window, world: World) -> None:
    # map
    for y in range(world.bounds.y):
        for x in range(world.bounds.x):
            stdscr.addstr(y, x, "_")

    # player
    stdscr.addstr(
        world.player.position.y,
        world.player.position.x,
        str(world.player.level),
        curses.color_pair(1),
    )

    # mobs
    for mob in world.mobs:
        stdscr.addstr(mob.position.y, mob.position.x, str(mob.level))

    # status bar
    status_bar_y = world.bounds.y
    status_bar_text = f"@@@@@ state={world.status} player={world.player.level} mobs={len(world.mobs)} @@@@@"

    stdscr.addstr(status_bar_y, 0, status_bar_text)

    stdscr.refresh()


def main(stdscr: window):
    # curses init
    curses.curs_set(0)  # hide cursor

    curses.init_pair(1, curses.COLOR_RED, curses.COLOR_BLACK)  # player color

    curses.halfdelay(3)  # progress automatically after .N s delay

    # game init
    player = Creature(level=2)
    bounds = Vector(150, 50)
    world = World(
        player=player,
        bounds=bounds,
        systems=[
            MobSpawningSystem(),
            MobDespawningSystem(),
            InteractionSystem(),
            MovementSystem(),
        ],
    )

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
