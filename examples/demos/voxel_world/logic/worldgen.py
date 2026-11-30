"""Deterministic, Blender-independent data generation for Voxel World."""

from __future__ import annotations

from typing import TypeAlias

import numpy as np

EXTENTS: tuple[int, ...] = (64, 96, 128, 192, 256)
DEFAULT_PARAMS: dict[str, float | int | bool] = {
    "seed": 301028692,
    "extent_idx": 2,
    "waterline": 36,
    "min_height": 34,
    "max_height": 78,
    "relief": 0.72,
    "roughness": 0.48,
    "broadness": 0.64,
    "step_bias": 0.14,
    "plant_density": 0.19,
    "tree_spacing": 4,
    "tree_broad": 49,
    "tree_spire": 25,
    "tree_red": 11,
    "tree_violet": 4,
    "tree_gold": 7,
    "tree_teal": 4,
    "show_water": True,
    "show_plants": True,
}

_U64_A = np.uint64(0x9E3779B185EBCA87)
_U64_B = np.uint64(0xC2B2AE3D27D4EB4F)
_U64_C = np.uint64(0x165667B19E3779F9)
_U64_D = np.uint64(0xD6E8FEB86659FD93)


def _mix(values: np.ndarray) -> np.ndarray:
    """A reversible-looking avalanche for unsigned coordinate words."""
    values = (values ^ (values >> np.uint64(29))) * _U64_A
    values = (values ^ (values >> np.uint64(32))) * _U64_B
    return values ^ (values >> np.uint64(28))


def _cell_words(seed: int, x: np.ndarray, z: np.ndarray, salt: int) -> np.ndarray:
    seed_word = np.uint64((seed * int(_U64_C)) & ((1 << 64) - 1))
    salt_word = np.uint64((salt * int(_U64_D)) & ((1 << 64) - 1))
    return _mix(seed_word ^ (x.astype(np.uint64) * _U64_A) ^ (z.astype(np.uint64) * _U64_B) ^ salt_word)


def _unit_words(words: np.ndarray) -> np.ndarray:
    return ((words >> np.uint64(11)).astype(np.float64)) * (1.0 / (1 << 53))


def _lattice_value(seed: int, x: np.ndarray, z: np.ndarray, spacing: int, salt: int) -> np.ndarray:
    """A compact, smooth value field made from independent hashed lattice cells."""
    gx = np.floor_divide(x, spacing)
    gz = np.floor_divide(z, spacing)
    fx = np.remainder(x, spacing).astype(np.float64) / spacing
    fz = np.remainder(z, spacing).astype(np.float64) / spacing
    # The cubic curtain reaches the adjacent lattice value smoothly without gradients.
    sx = fx * fx * (3.0 - 2.0 * fx)
    sz = fz * fz * (3.0 - 2.0 * fz)
    a = _unit_words(_cell_words(seed, gx, gz, salt))
    b = _unit_words(_cell_words(seed, gx + 1, gz, salt))
    c = _unit_words(_cell_words(seed, gx, gz + 1, salt))
    d = _unit_words(_cell_words(seed, gx + 1, gz + 1, salt))
    return (a + (b - a) * sx) + ((c + (d - c) * sx) - (a + (b - a) * sx)) * sz


def _as_number(params: dict[str, float | int | bool], key: str) -> float:
    value = params[key]
    if isinstance(value, bool):
        raise ValueError(f"{key} must be numeric")
    return float(value)


def _normalise(params: dict[str, float | int | bool]) -> dict[str, float | int | bool]:
    merged = dict(DEFAULT_PARAMS)
    merged.update(params)
    seed = int(_as_number(merged, "seed"))
    extent_idx = int(_as_number(merged, "extent_idx"))
    if not 1 <= seed <= 2_147_483_646:
        raise ValueError("seed must be between 1 and 2147483646")
    if not 0 <= extent_idx < len(EXTENTS):
        raise ValueError("extent_idx is outside EXTENTS")
    limits = {
        "waterline": (6.0, 48.0),
        "min_height": (0.0, 80.0),
        "max_height": (16.0, 160.0),
        "relief": (0.15, 1.0),
        "roughness": (0.0, 1.0),
        "broadness": (0.2, 1.0),
        "step_bias": (0.0, 0.75),
        "plant_density": (0.0, 0.8),
        "tree_spacing": (2.0, 16.0),
        "tree_broad": (0.0, 120.0),
        "tree_spire": (0.0, 120.0),
        "tree_red": (0.0, 120.0),
        "tree_violet": (0.0, 120.0),
        "tree_gold": (0.0, 120.0),
        "tree_teal": (0.0, 120.0),
    }
    for key, (low, high) in limits.items():
        value = _as_number(merged, key)
        if not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
        merged[key] = (
            int(value)
            if key
            in {
                "waterline",
                "min_height",
                "max_height",
                "tree_spacing",
                "tree_broad",
                "tree_spire",
                "tree_red",
                "tree_violet",
                "tree_gold",
                "tree_teal",
            }
            else value
        )
    if int(merged["max_height"]) < int(merged["min_height"]) + 8:
        raise ValueError("max_height must be at least 8 above min_height")
    if not isinstance(merged["show_water"], bool) or not isinstance(merged["show_plants"], bool):
        raise ValueError("show_water and show_plants must be booleans")
    merged["seed"] = seed
    merged["extent_idx"] = extent_idx
    return merged


FloraCell: TypeAlias = tuple[int, int, int, str]


def _leaf_kept(word: int, dx: int, dy: int, dz: int, *, edge: bool) -> bool:
    value = (word + (dx + 11) * 0x4F1BBCDC + (dy + 17) * 0x2C9277B5 + (dz + 13) * 0x6D2B79F5) & 0xFFFFFFFFFFFFFFFF
    mixed = (value ^ (value >> 27)) * 0x3C79AC492BA7B653 & 0xFFFFFFFFFFFFFFFF
    threshold = 6 if edge else 3
    return mixed % 17 >= threshold


def _broad_crown(x: int, ground: int, z: int, word: int, leaf_kind: str) -> list[FloraCell]:
    trunk_height = 5 + word % 4
    cells: list[FloraCell] = [(x, ground + level, z, "trunk") for level in range(1, trunk_height + 1)]
    crown_layers = ((-1, 2), (0, 2), (1, 2), (2, 1))
    for vertical, radius in crown_layers:
        y = ground + trunk_height + vertical
        for dz in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                distance = dx * dx + dz * dz
                if distance > radius * radius + 1:
                    continue
                edge = distance >= radius * radius
                if _leaf_kept(word, dx, vertical, dz, edge=edge):
                    cells.append((x + dx, y, z + dz, leaf_kind))
    branch_y = ground + trunk_height - 1
    for index, (dx, dz) in enumerate(((1, 0), (-1, 0), (0, 1), (0, -1))):
        if word & (1 << (index + 5)):
            cells.append((x + dx, branch_y, z + dz, "branch"))
    return cells


def _spire_crown(x: int, ground: int, z: int, word: int) -> list[FloraCell]:
    trunk_height = 9 + word % 6
    cells: list[FloraCell] = [(x, ground + level, z, "trunk_dark") for level in range(1, trunk_height + 1)]
    for level in range(3, trunk_height + 2):
        distance_from_top = trunk_height + 1 - level
        radius = min(2, max(1, 1 + distance_from_top // 3))
        if level % 2 == 0:
            radius = max(1, radius - 1)
        for dz in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                distance = dx * dx + dz * dz
                if distance > radius * radius + 1 or (dx == 0 and dz == 0 and level < trunk_height):
                    continue
                if _leaf_kept(word, dx, level, dz, edge=distance >= radius * radius):
                    cells.append((x + dx, ground + level, z + dz, "leaf_deep"))
    cells.append((x, ground + trunk_height + 1, z, "leaf_deep"))
    return cells


def _amber_crown(x: int, ground: int, z: int, word: int, leaf_kind: str) -> list[FloraCell]:
    trunk_height = 6 + word % 4
    cells: list[FloraCell] = [(x, ground + level, z, "trunk") for level in range(1, trunk_height + 1)]
    lean_x = -1 if word & 1 else 1
    lean_z = -1 if word & 2 else 1
    cells.extend(
        (
            (x + lean_x, ground + trunk_height - 1, z, "branch"),
            (x + lean_x, ground + trunk_height, z + lean_z, "branch"),
        )
    )
    for vertical, radius, offset_x, offset_z in (
        (-1, 2, 0, 0),
        (0, 2, lean_x, 0),
        (1, 2, 0, lean_z),
        (2, 1, lean_x, lean_z),
    ):
        for dz in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                distance = dx * dx + dz * dz
                if distance > radius * radius + 1:
                    continue
                if _leaf_kept(word, dx, vertical + 31, dz, edge=distance >= radius * radius):
                    cells.append((x + offset_x + dx, ground + trunk_height + vertical, z + offset_z + dz, leaf_kind))
    return cells


def _tree_style(word: int, altitude: int, high_mark: int, params: dict[str, float | int | bool]) -> str | None:
    weighted = [
        ("broad", int(params["tree_broad"])),
        ("spire", int(params["tree_spire"])),
        ("red", int(params["tree_red"])),
        ("violet", int(params["tree_violet"])),
        ("gold", int(params["tree_gold"])),
        ("teal", int(params["tree_teal"])),
    ]
    if altitude >= high_mark - 5:
        weighted = [(name, weight * 3 if name == "spire" else weight) for name, weight in weighted]
    total = sum(weight for _name, weight in weighted)
    if total <= 0:
        return None
    lane = (word >> 5) % total
    for name, weight in weighted:
        if lane < weight:
            return name
        lane -= weight
    return None


def _shape_elevations(
    seed: int,
    x: np.ndarray,
    z: np.ndarray,
    base: np.ndarray,
    params: dict[str, float | int | bool],
) -> np.ndarray:
    """Quantize broad terrain after adding broken slopes and local shelves."""
    minimum = int(params["min_height"])
    maximum = int(params["max_height"])
    base_min, base_max = float(base.min()), float(base.max())
    if base_max == base_min:
        return np.full(base.shape, minimum, dtype=np.int32)

    shaped = minimum + (base - base_min) / (base_max - base_min) * (maximum - minimum)
    roughness = float(params["roughness"])
    medium = _lattice_value(seed, x, z, 11, 127) - 0.5
    small = _lattice_value(seed, x, z, 4, 149) - 0.5
    shaped += medium * (1.2 + roughness * 2.2) + small * (1.0 + roughness * 2.8)

    # A sparse set of independently placed shelves creates usable patches on a
    # mountainside. Their feathered, noisy outlines interrupt contour bands
    # without turning every elevation into a global terrace.
    size = shaped.shape[0]
    rows, columns = np.indices(shaped.shape)
    boundary = _lattice_value(seed, x, z, 5, 173) - 0.5
    patch_spacing = max(16, round(size * (0.065 + 0.035 * float(params["broadness"]))))
    patch_chance = 0.20 + float(params["step_bias"]) * 0.52
    waterline = int(params["waterline"])
    half = size // 2
    for grid_z in range(patch_spacing // 2, size, patch_spacing):
        for grid_x in range(patch_spacing // 2, size, patch_spacing):
            word = int(
                _cell_words(
                    seed,
                    np.array([grid_x - half]),
                    np.array([grid_z - half]),
                    307,
                )[0]
            )
            if ((word >> 7) & 0xFFFF) / 0xFFFF > patch_chance:
                continue
            jitter_limit = max(2, patch_spacing // 3)
            center_x = grid_x + int((word >> 23) % (jitter_limit * 2 + 1)) - jitter_limit
            center_z = grid_z + int((word >> 39) % (jitter_limit * 2 + 1)) - jitter_limit
            center_x = min(size - 4, max(3, center_x))
            center_z = min(size - 4, max(3, center_z))
            shelf_height = round(float(shaped[center_z, center_x]))
            if shelf_height <= waterline + 2:
                continue
            radius_x = 5 + int((word >> 47) % 8)
            radius_z = 5 + int((word >> 53) % 8)
            distance = np.sqrt(((columns - center_x) / radius_x) ** 2 + ((rows - center_z) / radius_z) ** 2)
            outline = distance + boundary * (0.18 + roughness * 0.12)
            weight = np.clip((1.05 - outline) / 0.30, 0.0, 1.0)
            weight = weight * weight * (3.0 - 2.0 * weight)
            shelf_delta = np.clip(
                shelf_height - shaped,
                -(3.0 + (maximum - minimum) / 40.0),
                3.0 + (maximum - minimum) / 40.0,
            )
            shaped += shelf_delta * weight

    shaped_min, shaped_max = float(shaped.min()), float(shaped.max())
    if shaped_max == shaped_min:
        return np.full(shaped.shape, minimum, dtype=np.int32)
    scaled = minimum + (shaped - shaped_min) / (shaped_max - shaped_min) * (maximum - minimum)
    return np.rint(scaled).astype(np.int32)


def generate_world(params: dict[str, float | int | bool]) -> dict[str, object]:
    """Return compact column terrain and bounded decorative flora for a square world."""
    p = _normalise(params)
    size = EXTENTS[int(p["extent_idx"])]
    seed = int(p["seed"])
    waterline = int(p["waterline"])
    max_height = int(p["max_height"])
    axis = np.arange(size, dtype=np.int64) - size // 2
    x, z = np.meshgrid(axis, axis, indexing="xy")
    broad_spacing = max(11, round(size * (0.18 + 0.30 * float(p["broadness"]))))
    broad = _lattice_value(seed, x, z, broad_spacing, 17)
    regional = _lattice_value(seed, x, z, max(7, broad_spacing // 2), 43)
    detail = _lattice_value(seed, x, z, 5, 71)
    ridge = np.abs(_lattice_value(seed, x, z, max(9, broad_spacing - 3), 101) - 0.5)
    raw = (broad - 0.5) * 1.10 + (regional - 0.5) * 0.45 + (0.5 - ridge) * 0.34
    raw += (detail - 0.5) * (0.015 + 0.052 * float(p["roughness"]))
    # A soft outer shelf keeps every map edge usable and avoids abrupt generator seams.
    edge = np.minimum(size // 2 - np.abs(x), size // 2 - np.abs(z))
    shelf = np.clip(edge / max(3.0, size * 0.12), 0.0, 1.0)
    raw *= 0.58 + 0.42 * shelf
    # Keep the default world's visible proportions in the familiar broad-island
    # range while retaining this generator's independent field construction.
    amplitude = 25.0 + 56.0 * float(p["relief"])
    peak_boost = 18.0 + 24.0 * float(p["relief"])
    broad_peak = broad * broad - float(np.mean(broad * broad))
    base = waterline + 20 + raw * amplitude + broad_peak * peak_boost
    elevations = _shape_elevations(seed, x, z, base, p)
    high_mark = min(max_height, waterline + 32 + int(22 * float(p["relief"])))
    kinds = np.full((size, size), "meadow", dtype="<U6")
    kinds[elevations <= waterline + 2] = "silt"
    kinds[elevations >= high_mark] = "frost"
    flora_by_cell: dict[tuple[int, int, int], str] = {}
    planted = 0
    if bool(p["show_plants"]):
        forest_field = _lattice_value(seed, x, z, max(9, size // 11), 181)
        chance = float(p["plant_density"]) * (0.018 + 0.060 * forest_field * forest_field)
        candidates = _unit_words(_cell_words(seed, x, z, 223)) < chance
        candidates &= (elevations > waterline + 2) & (kinds == "meadow")
        candidates[:4, :] = False
        candidates[-4:, :] = False
        candidates[:, :4] = False
        candidates[:, -4:] = False
        planted_positions: list[tuple[int, int]] = []
        for zi, xi in np.argwhere(candidates):
            spacing = int(p["tree_spacing"])
            if any(abs(int(xi) - px) < spacing and abs(int(zi) - pz) < spacing for px, pz in planted_positions):
                continue
            height = int(elevations[zi, xi])
            kind_word = int(_cell_words(seed, np.array([x[zi, xi]]), np.array([z[zi, xi]]), 257)[0])
            style = _tree_style(kind_word, height, high_mark, p)
            if style is None:
                continue
            if style == "spire":
                tree = _spire_crown(int(xi), height, int(zi), kind_word)
            elif style == "red":
                tree = _amber_crown(int(xi), height, int(zi), kind_word, "leaf_red")
            elif style == "violet":
                tree = _broad_crown(int(xi), height, int(zi), kind_word, "leaf_violet")
            elif style == "gold":
                tree = _amber_crown(int(xi), height, int(zi), kind_word, "leaf_gold")
            elif style == "teal":
                tree = _broad_crown(int(xi), height, int(zi), kind_word, "leaf_teal")
            else:
                tree = _broad_crown(int(xi), height, int(zi), kind_word, "leaf_green")
            for cell_x, cell_y, cell_z, cell_kind in tree:
                if 0 <= cell_x < size and 0 <= cell_z < size and cell_y > int(elevations[cell_z, cell_x]):
                    flora_by_cell.setdefault((cell_x, cell_y, cell_z), cell_kind)
            planted_positions.append((int(xi), int(zi)))
            planted += 1
    flora = [(cell_x, cell_y, cell_z, kind) for (cell_x, cell_y, cell_z), kind in flora_by_cell.items()]
    return {
        "size": size,
        "waterline": waterline,
        "height_limit": int(elevations.max()) + 18,
        "seed": seed,
        "elevations": elevations.ravel().tolist(),
        "surface_kinds": kinds.ravel().tolist(),
        "flora_cells": flora,
        "flora_count": planted,
        "show_water": bool(p["show_water"]),
    }
