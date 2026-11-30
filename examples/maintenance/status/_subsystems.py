"""Subsystem status labels for the local development status panel."""

from __future__ import annotations

from ...i18n import native as _i18n
from ...shared import _surface_adapter
from ...shared._web_protocols import AvailabilityLike, HelperInfoLike, RuntimeInfoLike
from ._extractors import (
    _first_matching_blocker,
    _first_matching_code,
    _helper_info,
    _progress_items,
    _runtime_info,
    _runtime_package_info,
)
from ._labels import (
    _BLOCKER_LABELS,
    _HELPER_BLOCKER_CODES,
    _HELPER_LIFECYCLE_BLOCKER_CODES,
    _HELPER_STATUS_LABELS,
    _NATIVE_BRIDGE_BLOCKER_CODES,
    _NATIVE_BRIDGE_STATUS_LABELS,
    _PLATFORM_BLOCKER_CODES,
    _RUNTIME_PACKAGE_BLOCKER_CODES,
    _RUNTIME_PACKAGE_STATUS_LABELS,
    _WEB_RUNTIME_BLOCKER_CODES,
)

__all__ = (
    "_helper_status",
    "_native_bridge_status",
    "_runtime_package_status",
    "_symbol_status",
    "_web_runtime_status",
)


def _short_runtime_id(runtime_id: str) -> str:
    runtime_id = runtime_id.removeprefix("web_runtime_")
    if len(runtime_id) <= 18:
        return runtime_id
    return f"{runtime_id[:6]}...{runtime_id[-8:]}"


def _short_optional(value: str | None, *, length: int = 10) -> str | None:
    if value is None or not value:
        return None
    return value if len(value) <= length else value[:length]


def _runtime_diagnostic_detail(runtime: RuntimeInfoLike, helper: HelperInfoLike | None) -> str:
    parts: list[str] = []
    parts.append(f"ID {_short_runtime_id(runtime.runtime_id)}")
    parts.append(_i18n.format_iface("Blender Process {pid}", pid=runtime.process_id))
    if helper is not None and helper.pid is not None:
        parts.append(_i18n.format_iface("Background Process {pid}", pid=helper.pid))
    else:
        parts.append(_i18n.iface("Background Process --"))
    process_token = _short_optional(getattr(runtime, "process_token", None), length=14)
    if process_token is not None:
        parts.append(f"Pool {process_token}")
    parts.append(f"{runtime.platform}/{runtime.arch}")
    return " · ".join(parts)


def _web_runtime_status(availability: AvailabilityLike, codes: frozenset[str]) -> tuple[bool, str, str]:
    if _first_matching_code(codes, _WEB_RUNTIME_BLOCKER_CODES) is not None:
        return False, "Unavailable", _surface_adapter.describe_web_runtime_recovery_diagnostics()
    runtime = _runtime_info(availability)
    if runtime is None:
        return False, "Not Created", ""
    detail = _runtime_diagnostic_detail(runtime, _helper_info(availability))
    return True, "Shared", detail


def _native_bridge_status(codes: frozenset[str]) -> tuple[bool, str]:
    if _first_matching_code(codes, _WEB_RUNTIME_BLOCKER_CODES) is not None:
        return False, "Waiting for Shared Runtime"
    if _first_matching_code(codes, _PLATFORM_BLOCKER_CODES) is not None:
        return False, "Unsupported Platform"
    native_code = _first_matching_code(codes, _NATIVE_BRIDGE_BLOCKER_CODES)
    if native_code is None:
        return True, "Self-check Passed"
    return False, _NATIVE_BRIDGE_STATUS_LABELS.get(native_code, native_code.replace("_", " "))


def _symbol_status(
    availability: AvailabilityLike,
    codes: frozenset[str],
) -> tuple[bool, str, str, bool]:
    runtime = _runtime_info(availability)
    can_resolve_symbols = runtime is not None and runtime.platform == "windows"
    progress_messages = [
        getattr(item, "message", "")
        for item in _progress_items(availability)
        if getattr(item, "code", "") == "native_bridge_preparing"
    ]
    if progress_messages:
        return False, "Resolving", str(progress_messages[0]), True
    symbol_blocker = _first_matching_blocker(
        availability,
        ("native_bridge_symbol_config_missing", "native_bridge_symbol_config_failed"),
    )
    if symbol_blocker is not None:
        label = "Missing" if str(symbol_blocker.code) == "native_bridge_symbol_config_missing" else "Failed"
        return False, label, symbol_blocker.message, True
    native_blocker = _first_matching_code(codes, _NATIVE_BRIDGE_BLOCKER_CODES)
    if native_blocker is not None:
        return False, "Waiting for Bridge", "", can_resolve_symbols
    if runtime is not None and runtime.platform == "windows":
        return True, "Ready", "", True
    return True, "Not Required", "", False


def _helper_status(availability: AvailabilityLike, codes: frozenset[str]) -> tuple[bool, str]:
    if _first_matching_code(codes, _WEB_RUNTIME_BLOCKER_CODES) is not None:
        return False, "Waiting for Shared Runtime"
    if _first_matching_code(codes, _PLATFORM_BLOCKER_CODES) is not None:
        return False, "Unsupported Platform"
    package = _runtime_package_info(availability)
    helper = _helper_info(availability)
    if helper is not None:
        label = _HELPER_STATUS_LABELS.get(helper.status, helper.status.replace("_", " "))
        return helper.status == "running", label
    if package is not None:
        if package.status == "available":
            return False, "Not Started"
        label = _RUNTIME_PACKAGE_STATUS_LABELS.get(package.status, package.status.replace("_", " "))
        return False, label
    if _first_matching_code(codes, _HELPER_BLOCKER_CODES) is not None:
        return False, "Not Installed"
    helper_lifecycle_code = _first_matching_code(codes, _HELPER_LIFECYCLE_BLOCKER_CODES)
    if helper_lifecycle_code is not None:
        return False, _BLOCKER_LABELS.get(helper_lifecycle_code, helper_lifecycle_code.replace("_", " "))
    return True, "Ready"


def _runtime_package_status(availability: AvailabilityLike, codes: frozenset[str]) -> tuple[bool, str]:
    if _first_matching_code(codes, _WEB_RUNTIME_BLOCKER_CODES) is not None:
        return False, "Waiting for Shared Runtime"
    if _first_matching_code(codes, _PLATFORM_BLOCKER_CODES) is not None:
        return False, "Unsupported Platform"
    package = _runtime_package_info(availability)
    if package is not None:
        label = _RUNTIME_PACKAGE_STATUS_LABELS.get(package.status, package.status.replace("_", " "))
        runtime_version = getattr(package, "runtime_version", None)
        if package.status == "available" and isinstance(runtime_version, str) and runtime_version:
            label = f"{_i18n.iface(label)} · v{runtime_version}"
        return package.status == "available", label
    runtime_package_code = _first_matching_code(codes, _RUNTIME_PACKAGE_BLOCKER_CODES)
    if runtime_package_code is not None:
        return False, "Missing or Incomplete"
    if codes:
        return False, "Missing or Incomplete"
    if availability.status == "unimplemented":
        return False, "Runtime Hook Not Implemented"
    return True, "Ready"
