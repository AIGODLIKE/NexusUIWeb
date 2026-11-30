"""Extract validated status values from Web runtime availability snapshots."""

from __future__ import annotations

from typing import cast

from ...shared._web_protocols import (
    AvailabilityLike,
    BlockerLike,
    HelperInfoLike,
    RuntimeInfoLike,
    RuntimePackageLike,
    SessionInfoLike,
    SlotInfoLike,
    SourceInfoLike,
)

__all__ = (
    "_blocker_codes",
    "_diagnostic_items",
    "_first_matching_blocker",
    "_first_matching_code",
    "_has_symbol_preparation_progress",
    "_helper_info",
    "_progress_items",
    "_runtime_info",
    "_runtime_package_info",
    "_session_info",
)


def _blocker_codes(availability: AvailabilityLike) -> frozenset[str]:
    return frozenset(str(blocker.code) for blocker in availability.blockers)


def _progress_items(availability: AvailabilityLike) -> tuple[object, ...]:
    raw: object = getattr(availability, "progress", ())
    return cast(tuple[object, ...], raw) if isinstance(raw, tuple) else ()


def _diagnostic_items(availability: AvailabilityLike) -> tuple[object, ...]:
    raw: object = getattr(availability, "diagnostics", ())
    return cast(tuple[object, ...], raw) if isinstance(raw, tuple) else ()


def _first_matching_code(codes: frozenset[str], candidates: tuple[str, ...]) -> str | None:
    for candidate in candidates:
        if candidate in codes:
            return candidate
    return None


def _first_matching_blocker(availability: AvailabilityLike, candidates: tuple[str, ...]) -> BlockerLike | None:
    by_code = {str(blocker.code): blocker for blocker in availability.blockers}
    for candidate in candidates:
        blocker = by_code.get(candidate)
        if blocker is not None:
            return blocker
    return None


def _has_symbol_preparation_progress(availability: AvailabilityLike) -> bool:
    return any(getattr(item, "code", "") == "native_bridge_preparing" for item in _progress_items(availability))


def _runtime_info(availability: AvailabilityLike) -> RuntimeInfoLike | None:
    runtime = getattr(availability, "runtime", None)
    if runtime is None:
        return None
    runtime_id = getattr(runtime, "runtime_id", None)
    process_id = getattr(runtime, "process_id", None)
    platform_name = getattr(runtime, "platform", None)
    arch = getattr(runtime, "arch", None)
    platform_supported = getattr(runtime, "platform_supported", None)
    if (
        isinstance(runtime_id, str)
        and isinstance(process_id, int)
        and isinstance(platform_name, str)
        and isinstance(arch, str)
        and isinstance(platform_supported, bool)
    ):
        return cast(RuntimeInfoLike, runtime)
    return None


def _runtime_package_info(availability: AvailabilityLike) -> RuntimePackageLike | None:
    package = getattr(availability, "runtime_package", None)
    if package is None:
        return None
    status = getattr(package, "status", None)
    provider = getattr(package, "provider", None)
    message = getattr(package, "message", None)
    if isinstance(status, str) and isinstance(provider, str) and isinstance(message, str):
        return cast(RuntimePackageLike, package)
    return None


def _helper_info(availability: AvailabilityLike) -> HelperInfoLike | None:
    helper = getattr(availability, "helper", None)
    if helper is None:
        return None
    status = getattr(helper, "status", None)
    message = getattr(helper, "message", None)
    if isinstance(status, str) and isinstance(message, str):
        return cast(HelperInfoLike, helper)
    return None


def _slot_info(value: object) -> SlotInfoLike | None:
    slot_id = getattr(value, "slot_id", None)
    status = getattr(value, "status", None)
    message = getattr(value, "message", None)
    if (slot_id is None or isinstance(slot_id, int)) and isinstance(status, str) and isinstance(message, str):
        return cast(SlotInfoLike, value)
    return None


def _source_info(value: object) -> SourceInfoLike | None:
    source_value = getattr(value, "value", None)
    if isinstance(source_value, str):
        return cast(SourceInfoLike, value)
    return None


def _rect_info(value: object) -> object | None:
    x = getattr(value, "x", None)
    y = getattr(value, "y", None)
    width = getattr(value, "width", None)
    height = getattr(value, "height", None)
    if isinstance(x, int) and isinstance(y, int) and isinstance(width, int) and isinstance(height, int):
        return value
    return None


def _pixel_size_info(value: object) -> object | None:
    width = getattr(value, "width", None)
    height = getattr(value, "height", None)
    if isinstance(width, int) and isinstance(height, int):
        return value
    return None


def _session_info(value: object) -> SessionInfoLike | None:
    session_id = getattr(value, "session_id", None)
    plugin_id = getattr(value, "plugin_id", None)
    source = _source_info(getattr(value, "source", None))
    status = getattr(value, "status", None)
    slot = _slot_info(getattr(value, "slot", None))
    rect = _rect_info(getattr(value, "rect", None))
    css_viewport_size = _pixel_size_info(getattr(value, "css_viewport_size", None))
    pixel_size = _pixel_size_info(getattr(value, "pixel_size", None))
    scale_factor = getattr(value, "scale_factor", None)
    message = getattr(value, "message", None)
    debug_name = getattr(value, "debug_name", None)
    window_key = getattr(value, "window_key", None)
    if (
        isinstance(session_id, str)
        and isinstance(plugin_id, str)
        and source is not None
        and isinstance(status, str)
        and slot is not None
        and rect is not None
        and css_viewport_size is not None
        and pixel_size is not None
        and isinstance(scale_factor, float)
        and isinstance(message, str)
        and (debug_name is None or isinstance(debug_name, str))
        and (window_key is None or isinstance(window_key, str))
    ):
        return cast(SessionInfoLike, value)
    return None
