"""View3D context helpers for the Nexus UI Web demo panel."""

from __future__ import annotations

from typing import cast


def current_view3d_area_key(context: object) -> tuple[int, int] | None:
    """Return the current View3D area key for formal WebWindow attachment."""

    return current_area_key(context, area_type="VIEW_3D")


def current_view3d_window_region_size(context: object) -> tuple[int, int] | None:
    """Return the target View3D WINDOW region size used by visible demos."""

    return current_window_region_size(context, area_type="VIEW_3D")


def current_area_key(context: object, *, area_type: str | None = None) -> tuple[int, int] | None:
    """Return the current editor area key for formal WebWindow attachment."""

    window_pointer = _object_pointer(getattr(context, "window", None))
    area_pointer = _object_pointer(_resolve_area(context, area_type=area_type))
    if window_pointer is None or area_pointer is None:
        return None
    return (window_pointer, area_pointer)


def current_window_region_size(context: object, *, area_type: str | None = None) -> tuple[int, int] | None:
    """Return the current editor WINDOW region size used by visible demos."""

    area = _resolve_area(context, area_type=area_type)
    if area is None:
        return None
    for region in getattr(area, "regions", ()):
        if getattr(region, "type", None) != "WINDOW":
            continue
        width = _positive_int(getattr(region, "width", None))
        height = _positive_int(getattr(region, "height", None))
        if width is not None and height is not None:
            return (width, height)
    return None


def _resolve_area(context: object, *, area_type: str | None) -> object | None:
    area = getattr(context, "area", None)
    if area_type is None or getattr(area, "type", None) == area_type:
        return cast(object, area)
    screen = getattr(context, "screen", None)
    for candidate in getattr(screen, "areas", ()):
        if getattr(candidate, "type", None) == area_type:
            return cast(object, candidate)
    return None


def _positive_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _object_pointer(value: object) -> int | None:
    as_pointer = getattr(value, "as_pointer", None)
    if not callable(as_pointer):
        return None
    try:
        pointer = as_pointer()
    except (RuntimeError, TypeError):
        return None
    if isinstance(pointer, int) and not isinstance(pointer, bool):
        return pointer
    return None
