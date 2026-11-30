from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_BUILD_SCRIPT_ENTRYPOINTS = (
    "nexus_web/build_scripts/delivery/build_package.py",
    "nexus_web/build_scripts/delivery/check_installed_runtime.py",
    "nexus_web/build_scripts/delivery/install_local_runtime.py",
    "nexus_web/build_scripts/delivery/install_public_runtime.py",
    "nexus_web/build_scripts/delivery/validate_bridge_bundle.py",
    "nexus_web/build_scripts/delivery/verify_manifest_transition.py",
    "nexus_web/build_scripts/fetch_cef.py",
    "nexus_web/build_scripts/generators/embedded_sources.py",
    "nexus_web/build_scripts/generators/helper_protocols.py",
    "nexus_web/build_scripts/generators/native_contracts.py",
    "nexus_web/build_scripts/generators/release_version.py",
    "nexus_web/build_scripts/generators/provider_build.py",
    "nexus_web/build_scripts/generators/websdk.py",
    "nexus_web/build_scripts/macos/build_frame_broker.py",
    "nexus_web/build_scripts/macos/build_helper.py",
    "nexus_web/build_scripts/macos/build_native.py",
    "nexus_web/build_scripts/windows/bridge_build_proof.py",
    "nexus_web/build_scripts/macos/package_runtime.py",
    "nexus_web/build_scripts/macos/verify_native_compile.py",
    "nexus_web/build_scripts/windows/build_proof.py",
    "nexus_web/build_scripts/windows/helper_smoke.py",
    "nexus_web/build_scripts/windows/package_runtime.py",
    "nexus_web/build_scripts/windows/verify_native_compile.py",
    "nexus_web/build_scripts/windows/zig_resolver_build.py",
    "nexus_web/build_scripts/windows/zig_resolver_checks.py",
)
_ENTRYPOINT_HELP_TOKENS = {
    "nexus_web/build_scripts/delivery/install_public_runtime.py": ("--runtime-version",),
}


def test_build_script_entrypoint_inventory_is_complete() -> None:
    build_scripts_root = _REPO_ROOT / "nexus_web" / "build_scripts"
    discovered = {
        path.relative_to(_REPO_ROOT).as_posix()
        for path in build_scripts_root.rglob("*.py")
        if 'if __name__ == "__main__"' in path.read_text(encoding="utf-8")
    }

    assert discovered == set(_BUILD_SCRIPT_ENTRYPOINTS)


def test_windows_refresh_uses_the_current_resolver_build_cli() -> None:
    refresh_script = (
        _REPO_ROOT / "nexus_web/build_scripts/windows/Invoke-NexusWebWindowsRuntimeRefresh.ps1"
    ).read_text(encoding="utf-8-sig")

    assert "--zydis-root" not in refresh_script
    assert "--run-windows-smoke" in refresh_script


@pytest.mark.parametrize("relative_path", _BUILD_SCRIPT_ENTRYPOINTS)
def test_build_script_help_runs_outside_repository(tmp_path: Path, relative_path: str) -> None:
    result = subprocess.run(
        (sys.executable, str(_REPO_ROOT / relative_path), "--help"),
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
    for token in _ENTRYPOINT_HELP_TOKENS.get(relative_path, ()):
        assert token in result.stdout
