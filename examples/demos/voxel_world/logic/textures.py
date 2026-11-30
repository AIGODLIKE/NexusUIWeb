"""Project-owned coordinate textures for the neutral Voxel World example.

Each 16 x 16 image is derived directly from its material name, world seed,
and pixel coordinate.  That makes the result deterministic without retaining
mutable random state or depending on Blender and keeps every texture easy to
rebuild from source.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final, TypeAlias

TEXTURE_SIZE: Final = 16

_Color: TypeAlias = tuple[float, float, float, float]
_PixelRule: TypeAlias = Callable[[int, int, int, int, float], _Color]
_Texture: TypeAlias = tuple[int, int, tuple[float, ...]]
_MASK_64: Final = (1 << 64) - 1


def _pixel_word(seed: int, material_index: int, x: int, y: int, lane: int = 0) -> int:
    """Mix one coordinate into a stable unsigned word."""

    value = (
        seed
        + (material_index + 1) * 0x632BE59BD9B4E019
        + (x + 1) * 0x9E3779B97F4A7C15
        + (y + 1) * 0xD1B54A32D192ED03
        + (lane + 1) * 0x94D049BB133111EB
    ) & _MASK_64
    value = ((value ^ (value >> 30)) * 0xBF58476D1CE4E5B9) & _MASK_64
    value = ((value ^ (value >> 27)) * 0x94D049BB133111EB) & _MASK_64
    return value ^ (value >> 31)


def _unit(word: int) -> float:
    return ((word >> 11) & ((1 << 53) - 1)) / float(1 << 53)


def _scaled(color: _Color, factor: float) -> _Color:
    return (
        min(1.0, color[0] * factor),
        min(1.0, color[1] * factor),
        min(1.0, color[2] * factor),
        color[3],
    )


def _choice(word: int, colors: tuple[_Color, ...]) -> _Color:
    return colors[word % len(colors)]


def _speckle(base: _Color, accents: tuple[_Color, ...], amount: float) -> _PixelRule:
    def pixel(_seed: int, _x: int, _y: int, word: int, roll: float) -> _Color:
        return _choice(word >> 17, accents) if roll < amount else base

    return pixel


_MEADOW: Final[_Color] = (0.40, 0.64, 0.26, 1.0)
_MEADOW_ACCENTS: Final = (
    (0.31, 0.51, 0.19, 1.0),
    (0.36, 0.58, 0.22, 1.0),
    (0.48, 0.71, 0.31, 1.0),
)
_SOIL: Final[_Color] = (0.55, 0.40, 0.28, 1.0)
_SOIL_ACCENTS: Final = (
    (0.46, 0.33, 0.22, 1.0),
    (0.63, 0.47, 0.32, 1.0),
    (0.44, 0.44, 0.47, 1.0),
)
_FROST: Final[_Color] = (0.94, 0.96, 0.98, 1.0)


def _soil_pixel(_seed: int, _x: int, _y: int, word: int, roll: float) -> _Color:
    return _choice(word >> 19, _SOIL_ACCENTS) if roll < 0.35 else _SOIL


def _covered_side(cover: tuple[_Color, ...]) -> _PixelRule:
    def pixel(seed: int, x: int, y: int, word: int, roll: float) -> _Color:
        edge_word = _pixel_word(seed, 0, x, 0, lane=7)
        depth = 3 + edge_word % 3
        if y >= TEXTURE_SIZE - depth:
            return _choice(word >> 23, cover)
        return _soil_pixel(seed, x, y, word, roll)

    return pixel


def _water_pixel(_seed: int, _x: int, y: int, word: int, roll: float) -> _Color:
    base: _Color = (0.18, 0.42, 0.78, 0.72)
    band = 1.07 if y % 4 == 0 else 0.96 if y % 4 == 2 else 1.0
    return _scaled(base, band * (0.97 + roll * 0.06))


def _bark_pixel(tones: tuple[_Color, ...], knot: _Color) -> _PixelRule:
    def pixel(seed: int, x: int, _y: int, word: int, roll: float) -> _Color:
        if roll < 0.018:
            return knot
        column_word = _pixel_word(seed, 0, x // 2, 0, lane=11)
        return _scaled(_choice(column_word, tones), 0.95 + _unit(word >> 7) * 0.10)

    return pixel


def _ring_pixel(light: _Color, dark: _Color, rim: _Color) -> _PixelRule:
    center = (TEXTURE_SIZE - 1) * 0.5

    def pixel(_seed: int, x: int, y: int, word: int, roll: float) -> _Color:
        radius = max(abs(x - center), abs(y - center))
        color = rim if radius >= 7.0 else light if int(radius) % 2 == 0 else dark
        return _scaled(color, 0.97 + roll * 0.06)

    return pixel


def _leaf_pixel(base: _Color) -> _PixelRule:
    def pixel(_seed: int, _x: int, _y: int, _word: int, roll: float) -> _Color:
        factor = 0.72 if roll < 0.44 else 1.18 if roll < 0.53 else 1.0
        return _scaled(base, factor)

    return pixel


_RULES: Final[tuple[tuple[str, _PixelRule], ...]] = (
    ("meadow_top", _speckle(_MEADOW, _MEADOW_ACCENTS, 0.45)),
    ("meadow_side", _covered_side(_MEADOW_ACCENTS + (_MEADOW, _MEADOW))),
    ("frost_side", _covered_side((_FROST, (0.88, 0.92, 0.96, 1.0)))),
    (
        "silt",
        _speckle(
            (0.86, 0.79, 0.56, 1.0), ((0.79, 0.72, 0.51, 1.0), (0.91, 0.83, 0.59, 1.0), (0.73, 0.67, 0.48, 1.0)), 0.30
        ),
    ),
    ("frost", _speckle(_FROST, (_scaled(_FROST, 0.94), _scaled(_FROST, 0.97)), 0.25)),
    (
        "stone",
        _speckle(
            (0.52, 0.52, 0.54, 1.0), ((0.46, 0.46, 0.48, 1.0), (0.57, 0.57, 0.59, 1.0), (0.42, 0.42, 0.43, 1.0)), 0.30
        ),
    ),
    ("deep", _speckle((0.30, 0.30, 0.34, 1.0), ((0.25, 0.25, 0.29, 1.0), (0.36, 0.36, 0.41, 1.0)), 0.30)),
    ("soil", _soil_pixel),
    ("water", _water_pixel),
    (
        "stem_side",
        _bark_pixel(
            ((0.42, 0.30, 0.17, 1.0), (0.36, 0.25, 0.13, 1.0), (0.48, 0.35, 0.20, 1.0)), (0.30, 0.20, 0.10, 1.0)
        ),
    ),
    ("stem_end", _ring_pixel((0.60, 0.46, 0.28, 1.0), (0.48, 0.35, 0.20, 1.0), (0.36, 0.25, 0.13, 1.0))),
    (
        "trunk_dark_side",
        _bark_pixel(
            ((0.33, 0.23, 0.12, 1.0), (0.28, 0.19, 0.10, 1.0), (0.38, 0.27, 0.15, 1.0)), (0.22, 0.15, 0.08, 1.0)
        ),
    ),
    ("trunk_dark_end", _ring_pixel((0.48, 0.35, 0.19, 1.0), (0.38, 0.27, 0.14, 1.0), (0.28, 0.19, 0.10, 1.0))),
    ("leaf_green", _leaf_pixel((0.24, 0.50, 0.16, 1.0))),
    ("leaf_deep", _leaf_pixel((0.12, 0.36, 0.10, 1.0))),
    ("leaf_red", _leaf_pixel((0.80, 0.27, 0.27, 1.0))),
    ("leaf_violet", _leaf_pixel((0.61, 0.30, 0.83, 1.0))),
    ("leaf_gold", _leaf_pixel((0.83, 0.67, 0.12, 1.0))),
    ("leaf_teal", _leaf_pixel((0.16, 0.62, 0.56, 1.0))),
)


def _build_texture(seed: int, material_index: int, rule: _PixelRule) -> _Texture:
    pixels: list[float] = []
    for y in range(TEXTURE_SIZE):
        for x in range(TEXTURE_SIZE):
            word = _pixel_word(seed, material_index, x, y)
            pixels.extend(rule(seed, x, y, word, _unit(word)))
    return TEXTURE_SIZE, TEXTURE_SIZE, tuple(pixels)


def build_texture_set(seed: int) -> dict[str, _Texture]:
    """Return one deterministic RGBA texture for every renderer material."""

    if isinstance(seed, bool) or not isinstance(seed, int):
        raise TypeError("seed must be an integer")
    return {name: _build_texture(seed, index, rule) for index, (name, rule) in enumerate(_RULES)}
