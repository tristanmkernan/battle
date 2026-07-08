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
- [x] Growth on level-up
- [x] Consistent frame rate


- [] Loss
- [] Victory
- [] Pause
- [] Automated testing
- [] Improved mob AI

FIXME:

- [x] Mobs die after an extra movement
- [x] Disable input buffering so that holding down arrow key doesn't accumulate inputs
- [] Mobs interacting render in random order on position
- [] Enforce maximum level for creatures (or figure out how to render creatures past level 9)
"""

import curses
import enum
import random
import time

from abc import ABC, abstractmethod
from curses import wrapper, window
from dataclasses import dataclass, field
from itertools import count, groupby

#########
# Constants
###
######
#########

FPS = 5.0  # frames per second
FRAME_DURATION = 1.0 / FPS


#########
# Classes
###
######
#########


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
class Bounds:
    left: int
    right: int
    top: int
    bottom: int


ident_counter = count()


@dataclass(kw_only=True)
class Creature:
    level: int = 1  # bound [1, 9]
    dead: bool = False
    position: Vector = field(default_factory=lambda: Vector(0, 0))
    velocity: Vector = field(default_factory=lambda: Vector(0, 0))

    ident: int = field(default_factory=lambda: next(ident_counter))

    @property
    def bounds(self) -> Bounds:
        size = self.level // 3
        return Bounds(
            left=self.position.x - size,
            right=self.position.x + size,
            top=self.position.y - size,
            bottom=self.position.y + size,
        )


@dataclass(kw_only=True)
class World:
    bounds: Vector

    player: Creature
    mobs: list[Creature] = field(default_factory=list)

    systems: list[System] = field(default_factory=list)
    status: GameStatus = GameStatus.PLAYING


#########
# Systems
###
######
#########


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
    def intersecting(self, c1: Creature, c2: Creature) -> bool:
        # FIXME there's a more succint algorithm for 2d collisions...
        leftmost, rightmost = (c1, c2) if c1.bounds.left <= c2.bounds.left else (c2, c1)

        intersecting_horizontal = leftmost.bounds.right >= rightmost.bounds.left

        topmost, bottommost = (c1, c2) if c1.bounds.top <= c2.bounds.top else (c2, c1)

        intersecting_vertical = topmost.bounds.bottom >= bottommost.bounds.top

        return intersecting_horizontal and intersecting_vertical

    def process_interaction(self, c1: Creature, c2: Creature) -> None:
        same_level = c1.level == c2.level

        if same_level:
            # creatures rebound and are sent in a random direction
            for creature in [c1, c2]:
                creature.velocity = Vector(random.randint(0, 1), random.randint(0, 1))
        else:
            # creature with highest level consumes other
            higher, lower = (c1, c2) if c1.level > c2.level else (c2, c1)

            lower.dead = True
            higher.level += lower.level

    def tick(self, world: World) -> None:
        creatures = [world.player] + world.mobs

        # prevent c1 intersecting c2 and c2 intersecting c1
        # FIXME there's a better way to solve this
        seen = set()

        for c1 in creatures:
            for c2 in creatures:
                dedup_key = tuple(sorted([c1.ident, c2.ident]))

                if c1 is not c2 and not dedup_key in seen and self.intersecting(c1, c2):
                    seen.add(dedup_key)
                    self.process_interaction(c1, c2)

    def old_tick(self, world: World) -> None:
        creatures = [world.player] + world.mobs

        # group creatures on same location
        keyfunc = lambda c: c.position.to_tuple()
        creatures = sorted(creatures, key=keyfunc)

        for _, group in groupby(creatures, key=keyfunc):
            interacting_creatures = list(group)

            if len(interacting_creatures) == 1:
                continue


#########
# Core
###
######
#########


def process_action(stdscr: window, world: World) -> None:
    # NOTE: blocking, can be made unblocking with nodelay() or halfdelay()

    try:
        # if player enters move, delay until frame completes
        start_time = time.monotonic()

        key = stdscr.getkey()
        curses.flushinp()  # clear buffered keypresses

        end_time = time.monotonic()

        elapsed = end_time - start_time
        frame_remaining = FRAME_DURATION - elapsed

        if frame_remaining > 0:
            time.sleep(frame_remaining)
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


def render_creature(
    stdscr: window, world: World, creature: Creature, *, color: int | None = None
) -> None:
    # range + 1 so that (3, 3) renders creature at (3, 3)
    for y in range(creature.bounds.top, creature.bounds.bottom + 1):
        for x in range(creature.bounds.left, creature.bounds.right + 1):
            if 0 <= y < world.bounds.y and 0 <= x < world.bounds.x:
                stdscr.addstr(
                    y,
                    x,
                    str(creature.level),
                    curses.color_pair(color) if color else 0,
                )


def render(stdscr: window, world: World) -> None:
    # map
    for y in range(world.bounds.y):
        for x in range(world.bounds.x):
            stdscr.addstr(y, x, "_")

    # mobs
    for mob in world.mobs:
        render_creature(stdscr, world, mob, color=2)

    # player
    render_creature(stdscr, world, world.player, color=1)

    # status bar
    status_bar_y = world.bounds.y
    status_bar_text = f"@@@@@ state={world.status} player={world.player.level} mobs={len(world.mobs)} @@@@@"

    stdscr.addstr(status_bar_y, 0, status_bar_text)

    stdscr.refresh()


#########
# Main
###
######
#########


def main(stdscr: window):
    # curses init
    curses.curs_set(0)  # hide cursor

    curses.init_pair(1, curses.COLOR_RED, curses.COLOR_BLACK)  # player color
    curses.init_pair(2, curses.COLOR_BLUE, curses.COLOR_BLACK)  # mob color

    ## arg is units of tenths of seconds
    curses.halfdelay(
        int(FRAME_DURATION * 10)
    )  # progress automatically after .N s delay

    # game init
    player = Creature(level=2)
    bounds = Vector(150, 50)
    world = World(
        player=player,
        bounds=bounds,
        systems=[
            InteractionSystem(),
            MobDespawningSystem(),
            MobSpawningSystem(),
            MovementSystem(),
        ],
    )

    # clear screen
    stdscr.clear()

    try:
        while True:
            update(stdscr, world)
            render(stdscr, world)
    except Quit:
        pass


if __name__ == "__main__":
    wrapper(main)
