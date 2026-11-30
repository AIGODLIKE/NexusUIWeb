"""User-facing labels for the local Nexus UI Web panel."""

from __future__ import annotations

from ...i18n import native as _i18n
from ...shared._web_protocols import AvailabilityLike, BlockerLike

_REASON_LABELS: dict[str, str] = {
    "available": "Nexus UI Web is available",
    "web_runtime_unavailable": "The Web runtime is unavailable.",
    "runtime_package_missing": "The Web runtime package is missing or incomplete.",
    "runtime_package_incompatible": "The Web runtime package is incompatible.",
    "runtime_package_platform_mismatch": "The Web runtime package does not match this platform.",
    "runtime_package_corrupt": "The Web runtime package is damaged or missing required files.",
    "runtime_data_path_error": "The Web runtime data directory is not writable.",
    "native_bridge_preparing": "Nexus UI Web is preparing symbols for this Blender installation.",
    "helper_unavailable": "The background process is unavailable.",
    "unsupported_platform": "This platform is not currently supported by Nexus UI Web.",
    "unimplemented": "This build has not connected the Web runtime hooks yet.",
}
_BLOCKER_LABELS: dict[str, str] = {
    "web_runtime_unavailable": "The Web runtime is not ready.",
    "runtime_package_missing": "The Web runtime package has not been selected or installed in the expected location.",
    "runtime_package_incompatible": "The Web runtime package is incompatible.",
    "runtime_package_platform_mismatch": "The Web runtime package does not match this platform.",
    "runtime_package_corrupt": "The Web runtime package is damaged or missing required files.",
    "runtime_package_download_required": "Install the Web runtime package.",
    "runtime_package_upgrade_required": "Update the Web runtime package.",
    "runtime_data_path_error": "The Web runtime data directory is not writable.",
    "helper_start_failed": "The background process failed to start.",
    "helper_crashed": "The background process exited unexpectedly.",
    "helper_restart_limited": "The background process reached its restart limit.",
    "native_bridge_manifest_missing": "The native bridge manifest is missing.",
    "native_bridge_manifest_invalid": "The native bridge manifest is invalid.",
    "native_bridge_not_ready": "The native bridge is still a placeholder package.",
    "native_bridge_missing": "The native bridge is not installed.",
    "native_bridge_path_invalid": "The native bridge path is invalid.",
    "native_bridge_load_failed": "The native bridge library failed to load.",
    "native_bridge_symbol_missing": "The native bridge is missing required symbols.",
    "native_bridge_abi_mismatch": "The native bridge ABI version does not match.",
    "native_bridge_struct_size_mismatch": "The native bridge structure size does not match.",
    "native_bridge_invalid_metadata": "The native bridge returned invalid metadata.",
    "native_bridge_gpu_backend_unsupported": "The Windows native bridge GPU path requires Blender to use Vulkan.",
    "native_bridge_symbol_config_missing": "The native bridge is missing symbol configuration for this Blender installation.",
    "native_bridge_symbol_config_failed": "The native bridge symbol configuration failed.",
    "helper_missing": "The background process runtime is not installed.",
    "platform_unsupported": "This platform is outside the initial support scope.",
}
_NATIVE_BRIDGE_BLOCKER_CODES = (
    "native_bridge_manifest_missing",
    "native_bridge_manifest_invalid",
    "native_bridge_not_ready",
    "native_bridge_missing",
    "native_bridge_path_invalid",
    "native_bridge_load_failed",
    "native_bridge_symbol_missing",
    "native_bridge_abi_mismatch",
    "native_bridge_struct_size_mismatch",
    "native_bridge_invalid_metadata",
    "native_bridge_gpu_backend_unsupported",
    "native_bridge_symbol_config_missing",
    "native_bridge_symbol_config_failed",
)
_HELPER_BLOCKER_CODES = ("helper_missing",)
_HELPER_LIFECYCLE_BLOCKER_CODES = ("helper_start_failed", "helper_crashed", "helper_restart_limited")
_PLATFORM_BLOCKER_CODES = ("platform_unsupported",)
_WEB_RUNTIME_BLOCKER_CODES = ("web_runtime_unavailable",)
_RUNTIME_PACKAGE_BLOCKER_CODES = (
    "runtime_package_missing",
    "runtime_package_incompatible",
    "runtime_package_platform_mismatch",
    "runtime_package_corrupt",
    "runtime_package_download_required",
    "runtime_package_upgrade_required",
    "runtime_data_path_error",
)
_NATIVE_BRIDGE_STATUS_LABELS: dict[str, str] = {
    "native_bridge_manifest_missing": "Manifest Missing",
    "native_bridge_manifest_invalid": "Invalid Manifest",
    "native_bridge_not_ready": "Placeholder Package",
    "native_bridge_missing": "Not Installed",
    "native_bridge_path_invalid": "Invalid Path",
    "native_bridge_load_failed": "Load Failed",
    "native_bridge_symbol_missing": "Missing Symbols",
    "native_bridge_abi_mismatch": "ABI Mismatch",
    "native_bridge_struct_size_mismatch": "Structure Mismatch",
    "native_bridge_invalid_metadata": "Invalid Metadata",
    "native_bridge_gpu_backend_unsupported": "Vulkan Required",
    "native_bridge_symbol_config_missing": "Symbol Configuration Missing",
    "native_bridge_symbol_config_failed": "Symbol Configuration Failed",
}
_RUNTIME_PACKAGE_STATUS_LABELS: dict[str, str] = {
    "available": "Ready",
    "missing": "Not Selected",
    "incompatible": "Incompatible",
    "platform_mismatch": "Platform Mismatch",
    "corrupt": "Incomplete Files",
    "download_required": "Installation Required",
    "upgrade_required": "Update Required",
    "runtime_data_path_error": "Data Path Not Writable",
}
_HELPER_STATUS_LABELS: dict[str, str] = {
    "stopped": "Not Started",
    "starting": "Starting",
    "running": "Running",
    "stopping": "Stopping",
    "exited": "Exited",
    "crashed": "Crashed",
    "start_failed": "Start Failed",
    "restart_limited": "Restart Limited",
}
_SESSION_STATUS_LABELS: dict[str, str] = {
    "new": "New",
    "checking": "Checking",
    "starting_helper": "Starting Background Process",
    "starting_slot": "Starting Slot",
    "waiting_create_ack": "Waiting for Background Confirmation",
    "waiting_first_frame": "Waiting for First Frame",
    "running": "Running",
    "hidden": "Hidden",
    "closing": "Closing",
    "closed": "Closed",
    "error": "Error",
}
_SLOT_STATUS_LABELS: dict[str, str] = {
    "empty": "Unused",
    "starting": "Starting",
    "running": "Occupied",
    "stopping": "Stopping",
    "stopped": "Stopped",
    "faulted": "Faulted",
}


def display_reason(availability: AvailabilityLike) -> str:
    return _i18n.iface(_REASON_LABELS.get(availability.status, availability.reason))


def display_blocker(blocker: BlockerLike) -> str:
    label = _BLOCKER_LABELS.get(str(blocker.code))
    if label is None:
        return blocker.message
    label = _i18n.iface(label)
    detail_codes = {
        "web_runtime_unavailable",
        "native_bridge_symbol_config_missing",
        "native_bridge_symbol_config_failed",
    }
    if str(blocker.code) in detail_codes and blocker.message and blocker.message != label:
        return f"{label} {blocker.message}"
    return label
