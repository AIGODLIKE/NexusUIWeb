"""Blender-facing helpers kept lazy for the Nexus UI Web development panel."""

from __future__ import annotations

import re
from collections.abc import Callable
from importlib import import_module
from typing import Any, TypeAlias, cast

from ._blender_protocols import BpyModuleLike

View3DRoamOverlayHandle: TypeAlias = tuple[object, object]


def load_bpy_module() -> BpyModuleLike | None:
    try:
        module = import_module("bpy")
    except ModuleNotFoundError as exc:
        if exc.name == "bpy":
            return None
        raise
    return cast(BpyModuleLike, module)


def load_mathutils_module() -> Any | None:
    try:
        return import_module("mathutils")
    except ModuleNotFoundError as exc:
        if exc.name == "mathutils":
            return None
        raise


def _positive_float(value: object, *, fallback: float) -> float:
    if isinstance(value, int | float) and not isinstance(value, bool):
        normalized = float(value)
        if normalized > 0.0:
            return normalized
    return fallback


def _webui_package_parts() -> tuple[str, ...]:
    """Return the copied panel package root for legacy ``webui`` compatibility."""

    package_name = __package__ or __name__
    parts = tuple(part for part in package_name.split(".") if part)
    if "webui" in parts:
        package_index = parts.index("webui")
        return parts[: package_index + 1]
    return parts


def _sanitize_identifier(value: str) -> str:
    normalized = re.sub(r"[^0-9a-zA-Z_]+", "_", value).strip("_")
    if normalized == "":
        return "examples"
    if normalized[0].isdigit():
        return f"addon_{normalized}"
    return normalized


def _examples_debug_property_name() -> str:
    webui_parts = _webui_package_parts()
    if len(webui_parts) < 2 or webui_parts[-1] != "webui":
        return "examples_debug"
    host_leaf = webui_parts[-2]
    if host_leaf.lower() == "nexusui":
        return "nexus_debug"
    return f"{_sanitize_identifier(host_leaf).lower()}_debug"


def _current_examples_plugin_scale(module: BpyModuleLike) -> float:
    context = getattr(module, "context", None)
    window_manager = getattr(context, "window_manager", None)
    if window_manager is None:
        return 1.0
    debug_props = examples_debug_props_from_window_manager(window_manager)
    return _positive_float(getattr(debug_props, "scale_factor", 1.0), fallback=1.0)


def examples_debug_props_from_window_manager(window_manager: object | None) -> object | None:
    if window_manager is None:
        return None
    property_name = _examples_debug_property_name()
    debug_props: object | None = getattr(window_manager, property_name, None)
    if debug_props is None or not hasattr(debug_props, "scale_factor"):
        return None
    return debug_props


def current_examples_scale_multiplier(bpy: BpyModuleLike | None = None) -> float:
    """Return only the demo preference; the host owns display-scale calculation."""

    module = load_bpy_module() if bpy is None else bpy
    return 1.0 if module is None else _current_examples_plugin_scale(module)


def tag_view3d_redraw_from_context(context: object) -> bool:
    screen = getattr(context, "screen", None)
    areas = getattr(screen, "areas", ())
    tagged = False
    for area in areas:
        if getattr(area, "type", None) != "VIEW_3D":
            continue
        tag_redraw = getattr(area, "tag_redraw", None)
        if callable(tag_redraw):
            tag_redraw()
            tagged = True
    return tagged


def tag_view3d_redraw(bpy: BpyModuleLike) -> bool:
    context = getattr(bpy, "context", None)
    tagged = False
    if context is not None and tag_view3d_redraw_from_context(context):
        tagged = True
    window_manager = getattr(context, "window_manager", None)
    windows = getattr(window_manager, "windows", ())
    for window in windows:
        if tag_view3d_redraw_from_context(window):
            tagged = True
    return tagged


def find_largest_view3d_target(bpy: object) -> tuple[object, object, object] | None:
    """Return the largest 3D viewport displaying the current scene."""

    context = getattr(bpy, "context", None)
    scene = getattr(context, "scene", None)
    window_manager = getattr(context, "window_manager", None)
    windows = getattr(window_manager, "windows", ())
    best: tuple[float, object, object, object] | None = None
    for window in windows:
        if getattr(window, "scene", None) != scene:
            continue
        screen = getattr(window, "screen", None)
        areas = getattr(screen, "areas", ())
        for area in areas:
            if getattr(area, "type", None) != "VIEW_3D":
                continue
            regions = getattr(area, "regions", ())
            region = next((item for item in regions if getattr(item, "type", None) == "WINDOW"), None)
            if region is None:
                continue
            size = float(getattr(area, "width", 0)) * float(getattr(area, "height", 0))
            if best is None or size > best[0]:
                best = (size, window, area, region)
    if best is None:
        return None
    return best[1], best[2], best[3]


def _rectangle_triangles(
    left: float,
    bottom: float,
    right: float,
    top: float,
) -> tuple[tuple[float, float, float], ...]:
    return (
        (left, bottom, 0.0),
        (right, bottom, 0.0),
        (right, top, 0.0),
        (left, bottom, 0.0),
        (right, top, 0.0),
        (left, top, 0.0),
    )


def _crosshair_triangles(
    center_x: float,
    center_y: float,
    *,
    half_length: float,
    half_thickness: float,
) -> tuple[tuple[float, float, float], ...]:
    horizontal = _rectangle_triangles(
        center_x - half_length,
        center_y - half_thickness,
        center_x + half_length,
        center_y + half_thickness,
    )
    vertical = _rectangle_triangles(
        center_x - half_thickness,
        center_y - half_length,
        center_x + half_thickness,
        center_y + half_length,
    )
    return horizontal + vertical


def _make_view3d_roam_overlay_draw(
    bpy: object,
    area: object,
    region: object,
    shader_from_builtin: Callable[[str], object],
    batch_for_shader: Callable[[object, str, dict[str, object]], object],
    font_module: object,
    gpu_state: object,
    exit_label: str,
) -> Callable[[], None]:
    shader: object | None = None
    outline_batch: object | None = None
    foreground_batch: object | None = None
    hint_background_batch: object | None = None
    batch_size = (-1.0, -1.0)

    def draw() -> None:
        nonlocal shader, outline_batch, foreground_batch, hint_background_batch, batch_size

        context = getattr(bpy, "context", None)
        try:
            if getattr(context, "area", None) != area or getattr(context, "region", None) != region:
                return
            width = float(region.width)
            height = float(region.height)
        except (ReferenceError, TypeError, AttributeError):
            return
        if width <= 0.0 or height <= 0.0:
            return

        size = (width, height)
        try:
            if (
                shader is None
                or outline_batch is None
                or foreground_batch is None
                or hint_background_batch is None
                or size != batch_size
            ):
                center_x = width * 0.5
                center_y = height * 0.5
                shader = shader_from_builtin("UNIFORM_COLOR")
                outline_batch = batch_for_shader(
                    shader,
                    "TRIS",
                    {
                        "pos": _crosshair_triangles(
                            center_x,
                            center_y,
                            half_length=10.0,
                            half_thickness=2.0,
                        )
                    },
                )
                foreground_batch = batch_for_shader(
                    shader,
                    "TRIS",
                    {
                        "pos": _crosshair_triangles(
                            center_x,
                            center_y,
                            half_length=8.0,
                            half_thickness=0.75,
                        )
                    },
                )
                hint_background_batch = batch_for_shader(
                    shader,
                    "TRIS",
                    {
                        "pos": _rectangle_triangles(
                            center_x - 76.0,
                            height - 118.0,
                            center_x + 76.0,
                            height - 70.0,
                        )
                    },
                )
                batch_size = size
        except (ReferenceError, RuntimeError, TypeError, AttributeError):
            return

        blend_get = getattr(gpu_state, "blend_get", None)
        blend_set = getattr(gpu_state, "blend_set", None)
        previous_blend: object | None = None
        blend_changed = False
        if callable(blend_get) and callable(blend_set):
            try:
                previous_blend = blend_get()
                blend_set("ALPHA")
                blend_changed = True
            except (RuntimeError, TypeError):
                blend_changed = False
        try:
            bind = shader.bind
            uniform_float = shader.uniform_float
            draw_outline = outline_batch.draw
            draw_foreground = foreground_batch.draw
            draw_hint_background = hint_background_batch.draw
            bind()
            uniform_float("color", (0.02, 0.02, 0.02, 0.66))
            draw_hint_background(shader)
            uniform_float("color", (0.02, 0.02, 0.02, 1.0))
            draw_outline(shader)
            uniform_float("color", (0.95, 0.95, 0.95, 1.0))
            draw_foreground(shader)

            font_id = 0
            label = exit_label
            font_size = getattr(font_module, "size", None)
            dimensions = getattr(font_module, "dimensions", None)
            position = getattr(font_module, "position", None)
            color = getattr(font_module, "color", None)
            draw_text = getattr(font_module, "draw", None)
            if not all(callable(item) for item in (font_size, dimensions, position, color, draw_text)):
                return
            try:
                font_size(font_id, 21.0)
                text_width, _text_height = dimensions(font_id, label)
                text_x = max(12.0, (width - float(text_width)) * 0.5)
                text_y = max(12.0, height - 104.0)
                position(font_id, text_x + 1.0, text_y - 1.0, 0.0)
                color(font_id, 0.02, 0.02, 0.02, 0.88)
                draw_text(font_id, label)
                position(font_id, text_x, text_y, 0.0)
                color(font_id, 0.96, 0.96, 0.96, 1.0)
                draw_text(font_id, label)
            except (RuntimeError, ReferenceError, TypeError, AttributeError):
                pass
        except (ReferenceError, RuntimeError, TypeError, AttributeError):
            pass
        finally:
            if blend_changed and callable(blend_set):
                try:
                    blend_set(previous_blend)
                except (RuntimeError, TypeError):
                    pass

    return draw


def add_view3d_roam_overlay(
    bpy: object,
    area: object,
    region: object,
    *,
    exit_label: str = "ESC Exit",
) -> View3DRoamOverlayHandle | None:
    """Register the fixed crosshair and exit hint for one roam viewport."""

    types = getattr(bpy, "types", None)
    space_view3d = getattr(types, "SpaceView3D", None)
    draw_handler_add = getattr(space_view3d, "draw_handler_add", None)
    if not callable(draw_handler_add):
        return None
    try:
        gpu = import_module("gpu")
        batch_module = import_module("gpu_extras.batch")
        font_module = import_module("blf")
    except ModuleNotFoundError as exc:
        if exc.name in {"gpu", "gpu_extras", "gpu_extras.batch", "blf"}:
            return None
        raise
    shader = getattr(gpu, "shader", None)
    gpu_state = getattr(gpu, "state", None)
    shader_from_builtin = getattr(shader, "from_builtin", None)
    batch_for_shader = getattr(batch_module, "batch_for_shader", None)
    if not callable(shader_from_builtin) or not callable(batch_for_shader):
        return None
    callback = _make_view3d_roam_overlay_draw(
        bpy,
        area,
        region,
        shader_from_builtin,
        batch_for_shader,
        font_module,
        gpu_state,
        exit_label,
    )
    try:
        token = draw_handler_add(callback, (), "WINDOW", "POST_PIXEL")
    except (RuntimeError, TypeError, AttributeError):
        return None
    return (space_view3d, token)


def remove_view3d_roam_overlay(handle: View3DRoamOverlayHandle | None) -> None:
    if handle is None:
        return
    space_view3d, token = handle
    draw_handler_remove = getattr(space_view3d, "draw_handler_remove", None)
    if not callable(draw_handler_remove):
        return
    try:
        draw_handler_remove(token, "WINDOW")
    except (RuntimeError, ReferenceError, ValueError):
        return
