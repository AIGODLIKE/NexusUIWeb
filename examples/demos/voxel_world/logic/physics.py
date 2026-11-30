"""Pure, deterministic roaming physics for a generated Voxel World world.

Coordinates name cells by integer ``(x, y, z)`` positions.  A rover's ``feet``
position is continuous and lies at the centre of its footprint rather than at a
cell corner.  The module deliberately knows only the small world-data contract;
it has no display or Blender dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import cos, floor, inf, sin, sqrt
from typing import Final, TypeAlias

Cell: TypeAlias = tuple[int, int, int]
Normal: TypeAlias = tuple[int, int, int]
RayHit: TypeAlias = tuple[Cell, Normal]

# These values describe the neutral visualization's own scale, rather than an
# imitation of another game's movement model.
WALK_SPEED: Final = 3.65
PLAYER_RADIUS: Final = 0.28
PLAYER_HEIGHT: Final = 1.65
EYE_HEIGHT: Final = 1.48
REACH: Final = 4.25
GRAVITY: Final = 18.0
JUMP_SPEED: Final = sqrt(2.0 * GRAVITY * 0.82)
MAX_FRAME_TIME: Final = 0.12
MAX_SUBSTEP: Final = 1.0 / 120.0


@dataclass(frozen=True, slots=True)
class MotionIntent:
    """Local horizontal input, plus a request to jump when standing."""

    forward: float = 0.0
    sideways: float = 0.0
    jump: bool = False


@dataclass(frozen=True, slots=True)
class RoverState:
    """Continuous rover state.  ``velocity`` is ordered x, y, z."""

    feet: tuple[float, float, float]
    yaw: float = 0.0
    pitch: float = 0.0
    velocity: tuple[float, float, float] = (0.0, 0.0, 0.0)
    grounded: bool = False


class TerrainCollision:
    """Mutable collision view over immutable generated world data."""

    def __init__(
        self,
        size: int,
        waterline: int,
        elevations: tuple[int, ...],
        flora_cells: frozenset[Cell],
    ) -> None:
        self.size = size
        self.waterline = waterline
        self._elevations = elevations
        self._flora_cells = flora_cells
        self.removed_cells: set[Cell] = set()

    @classmethod
    def from_world(cls, world: dict[str, object]) -> TerrainCollision:
        """Create an independent mutable collision view for ``world``."""
        size = int(world["size"])
        raw_elevations = world["elevations"]
        if not isinstance(raw_elevations, (list, tuple)):
            raise ValueError("world elevations must be a sequence")
        elevations = tuple(int(value) for value in raw_elevations)
        if size <= 0 or len(elevations) != size * size:
            raise ValueError("world elevations do not match its square size")
        flora: set[Cell] = set()
        raw_flora = world.get("flora_cells", ())
        if not isinstance(raw_flora, (list, tuple)):
            raise ValueError("world flora_cells must be a sequence")
        for item in raw_flora:
            if not isinstance(item, (list, tuple)) or len(item) != 4:
                raise ValueError("flora cell must contain x, y, z, and kind")
            x, y, z, _kind = item
            flora.add((int(x), int(y), int(z)))
        return cls(size, int(world["waterline"]), elevations, frozenset(flora))

    def in_bounds(self, x: int, z: int) -> bool:
        return 0 <= x < self.size and 0 <= z < self.size

    def terrain_elevation(self, x: int, z: int) -> int | None:
        if not self.in_bounds(x, z):
            return None
        return self._elevations[z * self.size + x]

    def is_solid(self, x: int, y: int, z: int) -> bool:
        """Return whether an unremoved terrain or flora cell occupies a cell."""
        cell = (x, y, z)
        if cell in self.removed_cells or not self.in_bounds(x, z) or y < 0:
            return False
        elevation = self._elevations[z * self.size + x]
        return y <= elevation or cell in self._flora_cells

    def remove(self, x: int, y: int, z: int) -> bool:
        """Remove a presently solid, non-bottom cell and report success."""
        if y <= 0 or not self.is_solid(x, y, z):
            return False
        self.removed_cells.add((x, y, z))
        return True


def _collision(world: TerrainCollision | dict[str, object]) -> TerrainCollision:
    return world if isinstance(world, TerrainCollision) else TerrainCollision.from_world(world)


def locate_spawn(world: TerrainCollision | dict[str, object]) -> tuple[float, float, float]:
    """Choose a clear dry surface near the world's middle elevation."""
    collision = _collision(world)
    middle = (collision.size - 1) / 2.0
    candidates: list[tuple[int, int, int]] = []
    fallback: tuple[int, int, int] | None = None
    for z in range(collision.size):
        for x in range(collision.size):
            elevation = collision.terrain_elevation(x, z)
            assert elevation is not None
            if fallback is None or elevation > fallback[2]:
                fallback = (x, z, elevation)
            air_y = elevation + 1
            clear = all(not collision.is_solid(x, air_y + offset, z) for offset in range(3))
            if elevation > collision.waterline and clear:
                candidates.append((x, z, elevation))

    if candidates:
        low = min(elevation for _x, _z, elevation in candidates)
        high = max(elevation for _x, _z, elevation in candidates)
        target = (low + high) / 2.0
        x, z, elevation = min(
            candidates,
            key=lambda point: (
                abs(point[2] - target),
                (point[0] - middle) ** 2 + (point[1] - middle) ** 2,
                point[1],
                point[0],
            ),
        )
        return (x + 0.5, float(elevation + 1), z + 0.5)

    if fallback is None:
        raise ValueError("cannot locate a spawn in an empty world")
    x, z, elevation = fallback
    return (x + 0.5, float(elevation + 1), z + 0.5)


def eye_point(state: RoverState) -> tuple[float, float, float]:
    """Return the viewing origin for a rover."""
    x, y, z = state.feet
    return (x, y + EYE_HEIGHT, z)


def limit_pitch(value: float) -> float:
    """Keep pitch away from the singular straight-up and straight-down views."""
    return max(-1.5, min(1.5, float(value)))


def view_direction(yaw: float, pitch: float) -> tuple[float, float, float]:
    """Return a unit direction; yaw zero faces positive z."""
    bounded_pitch = limit_pitch(pitch)
    horizontal = cos(bounded_pitch)
    return (-sin(yaw) * horizontal, sin(bounded_pitch), cos(yaw) * horizontal)


def is_excavatable(world: TerrainCollision | dict[str, object], x: int, y: int, z: int) -> bool:
    """Only solid cells inside the map and above its protected base may be dug."""
    return y > 0 and _collision(world).is_solid(x, y, z)


def trace_cells(
    world: TerrainCollision | dict[str, object],
    origin: tuple[float, float, float],
    direction: tuple[float, float, float],
    max_distance: float = REACH,
) -> RayHit | None:
    """Traverse grid cells with DDA and return ``(cell, entry_normal)``.

    A ray which starts inside a solid reports that cell with a zero normal.  This
    makes the edge case explicit without inventing a direction that was never
    crossed.
    """
    collision = _collision(world)
    ox, oy, oz = origin
    dx, dy, dz = direction
    length = sqrt(dx * dx + dy * dy + dz * dz)
    if length == 0.0 or max_distance < 0.0:
        return None
    dx, dy, dz = dx / length, dy / length, dz / length
    x, y, z = floor(ox), floor(oy), floor(oz)
    if collision.is_solid(x, y, z):
        return ((x, y, z), (0, 0, 0))

    steps = (1 if dx > 0.0 else -1, 1 if dy > 0.0 else -1, 1 if dz > 0.0 else -1)
    deltas = (
        abs(1.0 / dx) if dx else inf,
        abs(1.0 / dy) if dy else inf,
        abs(1.0 / dz) if dz else inf,
    )
    positions = (ox, oy, oz)
    cells = (x, y, z)
    t_max = tuple(
        ((cell + 1 - point) / component if component > 0.0 else (point - cell) / -component if component < 0.0 else inf)
        for cell, point, component in zip(cells, positions, (dx, dy, dz))
    )

    while True:
        axis = min(range(3), key=lambda index: (t_max[index], index))
        distance = t_max[axis]
        if distance > max_distance:
            return None
        mutable_cells = list(cells)
        mutable_cells[axis] += steps[axis]
        cells = (mutable_cells[0], mutable_cells[1], mutable_cells[2])
        mutable_t_max = list(t_max)
        mutable_t_max[axis] += deltas[axis]
        t_max = (mutable_t_max[0], mutable_t_max[1], mutable_t_max[2])
        normal_values = [0, 0, 0]
        normal_values[axis] = -steps[axis]
        if collision.is_solid(*cells):
            return (cells, (normal_values[0], normal_values[1], normal_values[2]))


def _overlaps_solid(collision: TerrainCollision, feet: tuple[float, float, float]) -> bool:
    x, y, z = feet
    min_x, max_x = x - PLAYER_RADIUS, x + PLAYER_RADIUS
    min_y, max_y = y, y + PLAYER_HEIGHT
    min_z, max_z = z - PLAYER_RADIUS, z + PLAYER_RADIUS
    start_x, end_x = floor(min_x + 1e-9), floor(max_x - 1e-9)
    start_y, end_y = floor(min_y + 1e-9), floor(max_y - 1e-9)
    start_z, end_z = floor(min_z + 1e-9), floor(max_z - 1e-9)
    for cell_z in range(start_z, end_z + 1):
        for cell_x in range(start_x, end_x + 1):
            if not collision.in_bounds(cell_x, cell_z):
                return True
            for cell_y in range(start_y, end_y + 1):
                if collision.is_solid(cell_x, cell_y, cell_z):
                    return True
    return False


def _move_axis(
    collision: TerrainCollision, feet: tuple[float, float, float], axis: int, distance: float
) -> tuple[tuple[float, float, float], bool]:
    if distance == 0.0:
        return feet, False
    count = max(1, int(abs(distance) / 0.04) + 1)
    increment = distance / count
    position = list(feet)
    for _ in range(count):
        position[axis] += increment
        candidate = (position[0], position[1], position[2])
        if _overlaps_solid(collision, candidate):
            position[axis] -= increment
            return (position[0], position[1], position[2]), True
    return (position[0], position[1], position[2]), False


def _approach(value: float, target: float, maximum_change: float) -> float:
    return max(target, value - maximum_change) if value > target else min(target, value + maximum_change)


def advance(
    world: TerrainCollision | dict[str, object],
    state: RoverState,
    intent: MotionIntent,
    dt: float,
) -> RoverState:
    """Advance a rover with bounded substeps and axis-aligned solid collisions."""
    collision = _collision(world)
    elapsed = max(0.0, min(float(dt), MAX_FRAME_TIME))
    if elapsed == 0.0:
        return state
    count = max(1, int(elapsed / MAX_SUBSTEP) + 1)
    step_time = elapsed / count
    px, py, pz = state.feet
    vx, vy, vz = state.velocity
    grounded = state.grounded or _overlaps_solid(collision, (px, py - 0.015, pz))

    forward = max(-1.0, min(1.0, intent.forward))
    sideways = max(-1.0, min(1.0, intent.sideways))
    magnitude = sqrt(forward * forward + sideways * sideways)
    if magnitude > 1.0:
        forward, sideways = forward / magnitude, sideways / magnitude
    desired_x = -sin(state.yaw) * forward * WALK_SPEED + cos(state.yaw) * sideways * WALK_SPEED
    desired_z = cos(state.yaw) * forward * WALK_SPEED + sin(state.yaw) * sideways * WALK_SPEED
    if grounded and intent.jump:
        vy = JUMP_SPEED
        grounded = False

    for _ in range(count):
        horizontal_response = 24.0 if grounded else 9.0
        vx = _approach(vx, desired_x, horizontal_response * step_time)
        vz = _approach(vz, desired_z, horizontal_response * step_time)
        vy -= GRAVITY * step_time

        (px, py, pz), hit_x = _move_axis(collision, (px, py, pz), 0, vx * step_time)
        if hit_x:
            vx = 0.0
        (px, py, pz), hit_z = _move_axis(collision, (px, py, pz), 2, vz * step_time)
        if hit_z:
            vz = 0.0
        (px, py, pz), hit_y = _move_axis(collision, (px, py, pz), 1, vy * step_time)
        if hit_y:
            grounded = vy < 0.0
            vy = 0.0
        else:
            grounded = False

    return RoverState((px, py, pz), state.yaw, limit_pitch(state.pitch), (vx, vy, vz), grounded)
