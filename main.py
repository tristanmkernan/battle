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
- [x] Loss
- [x] Pause
- [~] Victory (is there victory? maybe just elapsed time for survival?)
- [x] Improved mob AI

- [] Automated testing

FIXME:

- [x] Mobs die after an extra movement
- [x] Disable input buffering so that holding down arrow key doesn't accumulate inputs
- [x] Enforce maximum level for creatures (or figure out how to render creatures past level 9)

- [] Mobs interacting render in random order on position
- [] Key buffering still isn't quite smooth
- [] Mobs may go past each other on movement phase and never interact
"""

import curses
import enum
import math
import random
import time

from abc import ABC, abstractmethod
from curses import wrapper, window
from dataclasses import dataclass, field
from itertools import count

#########
# Constants
###
######
#########

FPS = 5.0  # frames per second
FRAME_DURATION = 1.0 / FPS

MAP_BOUNDS = (80, 40)

BORDER_CHAR = "#"
EMPTY_SPACE_CHAR = "."

MAX_LEVEL = 21

#########
# Classes
###
######
#########


class GameState(enum.Enum):
    PLAYING = enum.auto()
    VICTORY = enum.auto()
    DEAD = enum.auto()
    PAUSED = enum.auto()


class Action:
    NO_INPUT = object()


class Quit(Exception):
    pass


class Restart(Exception):
    pass


class System(ABC):
    def skip(self, world: World) -> bool:
        return False

    @abstractmethod
    def tick(self, world: World) -> None: ...


@dataclass
class Vector:
    x: int = 0
    y: int = 0

    def to_tuple(self):
        return (self.x, self.y)

    def dist(self, other: Vector) -> float:
        return math.sqrt((other.x - self.x) ** 2 + (other.y - self.y) ** 2)

    def normalize(self) -> Vector:
        """Return a new vector on the unit square"""
        angle = math.atan2(self.y, self.x)

        if math.pi * (-7 / 16) <= angle < math.pi * (-5 / 16):
            return Vector(-1, -1)
        elif math.pi * (-5 / 16) <= angle < math.pi * (-3 / 16):
            return Vector(0, -1)
        elif math.pi * (-3 / 16) <= angle < math.pi * (-1 / 16):
            return Vector(1, -1)
        elif math.pi * (-1 / 16) <= angle < math.pi * (1 / 16):
            return Vector(1, 0)
        elif math.pi * (1 / 16) <= angle < math.pi * (3 / 16):
            return Vector(1, 1)
        elif math.pi * (3 / 16) <= angle < math.pi * (5 / 16):
            return Vector(0, 1)
        elif math.pi * (5 / 16) <= angle < math.pi * (7 / 16):
            return Vector(-1, 1)
        elif math.pi * (7 / 16) <= angle or angle < math.pi * (-7 / 16):
            return Vector(-1, 0)

        raise ValueError


@dataclass(kw_only=True)
class Bounds:
    left: int
    right: int
    top: int
    bottom: int


@dataclass(kw_only=True)
class Behavior:
    # implicit for now
    # state: BehaviorState = BehaviorState.IDLE
    duration: int = 0


ident_counter = count()

icons = ["@", "#", "$", "%", "&", "!"]


def random_icon():
    return random.choice(icons)


def random_color():
    return random.randint(2, 5)


@dataclass(kw_only=True)
class Creature:
    level: int = 1  # bound [1, 9]
    consumed: int = 0
    dead: bool = False

    icon: str = field(default_factory=random_icon)
    color: int = field(default_factory=random_color)

    position: Vector = field(default_factory=Vector)
    velocity: Vector = field(default_factory=Vector)

    behavior: Behavior = field(default_factory=Behavior)

    ident: int = field(default_factory=lambda: next(ident_counter))

    @property
    def bounds(self) -> Bounds:
        size = max((self.level - 1) // 2, 0)

        return Bounds(
            left=self.position.x - size,
            right=self.position.x + size,
            top=self.position.y - size,
            bottom=self.position.y + size,
        )

    def consume(self, creature: Creature) -> None:
        # TODO should slow down accumulation/growth
        self.level = min(MAX_LEVEL, self.level + 1)
        self.consumed += 1


@dataclass(kw_only=True)
class GameStats:
    elapsed: float = 0.0
    max_consumed: int = 0


@dataclass(kw_only=True)
class World:
    bounds: Bounds
    borders: Bounds

    player: Creature
    mobs: list[Creature] = field(default_factory=list)

    systems: list[System] = field(default_factory=list)
    state: GameState = GameState.PLAYING
    stats: GameStats = field(default_factory=GameStats)


#########
# Systems
###
######
#########


class MobSpawningSystem(System):
    def __init__(self) -> None:
        self.counter = 0

    # TODO could have a "only playing" system mixin
    def skip(self, world: World) -> bool:
        return world.state != GameState.PLAYING

    def tick(self, world: World) -> None:
        # every N ticks, spawn a new mob in a random location
        self.counter += 1

        if self.counter % 5 == 0:
            mob = Creature(
                level=random.randint(1, 3),
                position=Vector(
                    random.randint(world.bounds.left, world.bounds.right - 1),
                    random.randint(world.bounds.top, world.bounds.bottom - 1),
                ),
                velocity=Vector(),
            )
            world.mobs.append(mob)


class MobDespawningSystem(System):
    def tick(self, world: World) -> None:
        world.mobs = [mob for mob in world.mobs if not mob.dead]


class MobBehaviorSystem(System):
    def skip(self, world: World) -> bool:
        return world.state != GameState.PLAYING

    def behavior_tick(self, mob: Creature, world: World) -> None:
        """
        Basic mob behavior:
        - Find closest creature (if multiple, pick random one)
        - If lower level, pursue
        - If higher level, flee
        - If same level, move in random direction

        Behavior is maintained for random number of ticks.

        TODO behavior should be targeted, that is, fleeing a mob should remember the mob to flee,
        same for chasing. Otherwise if chased mob is fleeing, won't end up chasing it correctly.
        """

        mob.behavior.duration -= 1

        # continue with existing behavior
        if mob.behavior.duration >= 0:
            return

        # behavior adjustment
        def dist_keyfunc(other: Creature) -> float:
            if mob is other:
                return float("inf")

            return mob.position.dist(other.position)

        closest_mob = min(world.mobs, key=dist_keyfunc)

        if closest_mob.level > mob.level:
            # flee
            mob.velocity = Vector(
                mob.position.x - closest_mob.position.x,
                mob.position.y - closest_mob.position.y,
            ).normalize()
        elif closest_mob.level < mob.level:
            # chase
            mob.velocity = Vector(
                closest_mob.position.x - mob.position.x,
                closest_mob.position.y - mob.position.y,
            ).normalize()
        else:
            # ramble (also handles case where mob is all alone)
            mob.velocity = Vector(random.randint(-1, 1), random.randint(-1, 1))

        mob.behavior.duration = random.randint(3, 6)

    def tick(self, world: World) -> None:
        for mob in world.mobs:
            self.behavior_tick(mob, world)


class MovementSystem(System):
    def skip(self, world: World) -> bool:
        return world.state != GameState.PLAYING

    def tick(self, world: World) -> None:
        for entity in [world.player] + world.mobs:
            entity.position.x += entity.velocity.x
            entity.position.y += entity.velocity.y

            if entity.position.x >= world.bounds.right:
                entity.position.x = world.bounds.left
            elif entity.position.x < world.bounds.left:
                entity.position.x = world.bounds.right - 1

            if entity.position.y >= world.bounds.bottom:
                entity.position.y = world.bounds.top
            elif entity.position.y < world.bounds.top:
                entity.position.y = world.bounds.bottom - 1


class InteractionSystem(System):
    def skip(self, world: World) -> bool:
        return world.state != GameState.PLAYING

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
            # random creature wins
            victor, loser = random.sample([c1, c2], k=2)
        else:
            # creature with highest level consumes other
            victor, loser = (c1, c2) if c1.level > c2.level else (c2, c1)

        loser.dead = True

        victor.consume(loser)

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


class GameStateSystem(System):
    def tick(self, world: World) -> None:
        if world.player.dead:
            world.state = GameState.DEAD


class GameStatsSystem(System):
    def __init__(self) -> None:
        self.started_at = time.monotonic()

    def skip(self, world: World) -> bool:
        return world.state != GameState.PLAYING

    def tick(self, world: World) -> None:
        world.stats.elapsed = time.monotonic() - self.started_at
        world.stats.max_consumed = max(c.consumed for c in [world.player] + world.mobs)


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

        curses.flushinp()  # clear buffered keypresses, wait for new keypress
        key = stdscr.getkey()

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

        case "p":
            if world.state == GameState.PLAYING:
                world.state = GameState.PAUSED
            elif world.state == GameState.PAUSED:
                world.state = GameState.PLAYING
        case "q":
            raise Quit()
        case "r":
            raise Restart()


def tick(world: World) -> None:
    for system in world.systems:
        if not system.skip(world):
            system.tick(world)


def update(stdscr: window, world: World) -> None:
    process_action(stdscr, world)
    tick(world)


def draw_horizontal_line(
    stdscr: window, world: World, y: int, start: int, end: int, char: str, opts: int
) -> None:
    start = max(world.bounds.left, start)
    end = min(world.bounds.right, end)

    for x in range(start, end + 1):
        stdscr.addstr(y, x, char, opts)


def draw_vertical_line(
    stdscr: window, world: World, x: int, start: int, end: int, char: str, opts: int
) -> None:
    start = max(world.bounds.top, start)
    end = min(world.bounds.bottom, end)

    for y in range(start, end + 1):
        stdscr.addstr(y, x, char, opts)


def render_creature(stdscr: window, world: World, creature: Creature) -> None:
    # FIXME border rendering not quite right, crashes when out of world bounds

    bounds = creature.bounds

    # range + 1 so that (3, 3) renders creature at (3, 3) size
    for hline in (bounds.top, bounds.bottom):
        draw_horizontal_line(
            stdscr,
            world,
            hline,
            bounds.left,
            bounds.right,
            creature.icon,
            curses.color_pair(creature.color),
        )

    for vline in (bounds.left, bounds.right):
        draw_vertical_line(
            stdscr,
            world,
            vline,
            bounds.top,
            bounds.bottom,
            creature.icon,
            curses.color_pair(creature.color),
        )

    # draw creature level at position
    stdscr.addstr(
        creature.position.y,
        creature.position.x,
        str(creature.level),
        curses.color_pair(creature.color),
    )


def render(stdscr: window, world: World) -> None:
    # map

    ## map borders
    for y in range(world.borders.top, world.borders.bottom):
        for x in range(world.borders.left, world.borders.right):
            stdscr.addstr(y, x, BORDER_CHAR)

    ## map content
    for y in range(world.bounds.top, world.bounds.bottom):
        for x in range(world.bounds.left, world.bounds.right):
            stdscr.addstr(y, x, EMPTY_SPACE_CHAR)

    # mobs
    for mob in world.mobs:
        render_creature(stdscr, world, mob)

    # player
    render_creature(stdscr, world, world.player)

    # status bar
    status_bar_y = world.bounds.bottom + 2
    status_bar_text = (
        f"@@@@@ state={world.state} level={world.player.level} mobs={len(world.mobs)}"
        f" maxconsumed={world.stats.max_consumed} elapsed={world.stats.elapsed:.1f}"
    )
    controls_bar_y = status_bar_y + 1
    controls_bar_text = f"@@@@@ move=wasd (un)pause=p quit=q restart=r"

    stdscr.addstr(status_bar_y, 0, status_bar_text)
    stdscr.addstr(controls_bar_y, 0, controls_bar_text)

    stdscr.refresh()


#########
# Main
###
######
#########


def init_game() -> World:

    width, height = MAP_BOUNDS
    bounds = Bounds(left=1, right=1 + width, top=1, bottom=1 + height)
    borders = Bounds(
        left=bounds.left - 1,
        right=bounds.right + 1,
        top=bounds.top - 1,
        bottom=bounds.bottom + 1,
    )

    player = Creature(
        level=2,
        position=Vector(
            random.randint(bounds.left, bounds.right),
            random.randint(bounds.top, bounds.bottom),
        ),
        color=1,
        icon="#",
    )

    world = World(
        player=player,
        bounds=bounds,
        borders=borders,
        systems=[
            InteractionSystem(),
            GameStateSystem(),
            GameStatsSystem(),
            MobDespawningSystem(),
            MobSpawningSystem(),
            MobBehaviorSystem(),
            MovementSystem(),
        ],
    )

    return world


def main(stdscr: window):
    # curses init
    curses.curs_set(0)  # hide cursor

    curses.init_pair(1, curses.COLOR_RED, curses.COLOR_BLACK)  # player color

    # mobs color (1-5)
    curses.init_pair(2, curses.COLOR_BLUE, curses.COLOR_BLACK)
    curses.init_pair(3, curses.COLOR_GREEN, curses.COLOR_BLACK)
    curses.init_pair(4, curses.COLOR_YELLOW, curses.COLOR_BLACK)
    curses.init_pair(5, curses.COLOR_MAGENTA, curses.COLOR_BLACK)

    ## arg is units of tenths of seconds
    curses.halfdelay(
        int(FRAME_DURATION * 10)
    )  # progress automatically after .N s delay

    # game init
    world = init_game()

    # clear screen
    stdscr.clear()

    while True:
        try:
            update(stdscr, world)
            render(stdscr, world)
        except Restart:
            world = init_game()
        except Quit:
            break


if __name__ == "__main__":
    wrapper(main)
