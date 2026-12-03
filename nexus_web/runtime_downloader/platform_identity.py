"""Runtime package compatibility identity for the current platform."""

from __future__ import annotations

from pathlib import Path

from ..cef.version_config import MACOS_CEF_PLATFORM_KEY, WINDOWS_CEF_PLATFORM_KEY, load_cef_build_config
from ..contracts.availability import WebRuntimePackageInfo
from ..native.platforms import current_native_bridge_platform
from ..runtime.availability.checks.preflight import check_runtime_package_for_runtime
from ..runtime.availability.package.install_model import PublicRuntimeInstallError
from ..runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from .model import RuntimeCompatibilityIdentity


def current_compatibility_identity() -> RuntimeCompatibilityIdentity:
    layout = current_native_bridge_platform()
    if layout is None:
        raise PublicRuntimeInstallError("Nexus UI Web is not available on this platform.")
    platform_key = MACOS_CEF_PLATFORM_KEY if layout.platform_name == "macos" else WINDOWS_CEF_PLATFORM_KEY
    cef_config = load_cef_build_config(platform_key)
    return RuntimeCompatibilityIdentity(
        platform=layout.platform_name,
        arch=layout.arch,
        cef_version=cef_config.cef_version,
        chromium_version=cef_config.chromium_version,
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=layout.bridge_abi,
    )


def current_runtime_package_info(web_root: Path) -> WebRuntimePackageInfo | None:
    """Return the current platform package info, or ``None`` when unsupported."""

    layout = current_native_bridge_platform()
    if layout is None:
        return None
    return check_runtime_package_for_runtime(web_root, layout).info


__all__ = ["current_compatibility_identity", "current_runtime_package_info"]
