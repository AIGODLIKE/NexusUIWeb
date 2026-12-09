from __future__ import annotations

import json
import plistlib
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from nexus_web.contracts.availability import (
    WebRuntimeAvailabilityStatus,
    WebRuntimeBlockerCode,
    WebRuntimePackageStatus,
)
from nexus_web.contracts.json import JSONValue, stable_json_file_text
from nexus_web.identity.runtime import MACOS_RUNTIME_ICON_FILE_NAME, PRODUCT_NAME
from nexus_web.native.abi import supported_bridge_abi
from nexus_web.native.platforms import NativeBridgePlatform
from nexus_web.runtime.availability import package as runtime_package
from nexus_web.runtime.availability.checks import lightweight as lightweight_checks
from nexus_web.runtime.availability.checks.lightweight import probe_lightweight_availability
from nexus_web.runtime.availability.package import (
    RuntimePackageCheck,
    check_runtime_package,
    public_runtime,
)
from nexus_web.runtime.availability.package import discovery as package_discovery
from nexus_web.runtime.availability.package import macos as macos_package
from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL


def _macos_layout() -> NativeBridgePlatform:
    return NativeBridgePlatform(
        platform_name="macos",
        arch="arm64",
        bridge_abi=supported_bridge_abi("macos", "arm64"),
        bridge_filename="libnexus_web_bridge_macos_arm64.dylib",
    )


def _windows_layout() -> NativeBridgePlatform:
    return NativeBridgePlatform(
        platform_name="windows",
        arch="x64",
        bridge_abi=supported_bridge_abi("windows", "x64"),
        bridge_filename="nexus_web_bridge_windows_x64.dll",
    )


def _public_layout_for_tmp_home(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    native_layout: NativeBridgePlatform,
) -> public_runtime.PublicRuntimePackageLayout:
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path)
    layout = public_runtime.runtime_package_layout_for_platform(native_layout)
    if layout is None:
        raise AssertionError("expected supported public runtime package layout")
    return layout


def _use_lightweight_layout(monkeypatch: pytest.MonkeyPatch, native_layout: NativeBridgePlatform) -> None:
    monkeypatch.setattr(lightweight_checks, "current_native_bridge_platform", lambda: native_layout)


def test_stable_json_file_text_sorts_indents_escapes_and_ends_with_newline() -> None:
    payload: dict[str, JSONValue] = {"b": 2, "a": "é"}

    assert stable_json_file_text(payload) == '{\n  "a": "\\u00e9",\n  "b": 2\n}\n'


def test_macos_runtime_identity_and_explicit_hash_check(tmp_path: Path) -> None:
    app = tmp_path / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    _write_macos_runtime_app(app)
    identity = macos_package.load_macos_runtime_identity(macos_package.macos_runtime_identity_path(app))

    macos_package.validate_macos_runtime_package(app, identity, verify_hashes=True)

    assert identity.kind == macos_package.MACOS_RUNTIME_KIND
    assert identity.platform == macos_package.MACOS_RUNTIME_PLATFORM
    assert identity.arch == macos_package.MACOS_RUNTIME_ARCH
    assert identity.runtime_version == "local-debug"
    assert identity.bridge_abi == _macos_layout().bridge_abi

    (app / Path(macos_package.MACOS_RUNTIME_HASH_CHECK_ENTRIES[0])).write_bytes(b"changed")
    with pytest.raises(macos_package.MacOSRuntimeIdentityError, match="hash mismatch"):
        macos_package.validate_macos_runtime_package(app, identity, verify_hashes=True)


@pytest.mark.parametrize("major", (150, 154, 999))
@pytest.mark.parametrize("field", ("required_entries", "file_sha256"))
def test_macos_identity_resource_coverage_depends_on_known_sdk_layout(tmp_path: Path, major: int, field: str) -> None:
    app = tmp_path / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    _write_macos_runtime_app(app)
    payload = json.loads(macos_package.macos_runtime_identity_path(app).read_bytes())
    payload["cef_version"] = f"{major}.0+chromium-{major}.0"
    payload["chromium_version"] = f"{major}.0"
    resource = next(path for path in payload["required_entries"] if path.endswith("/resources.pak"))
    if field == "required_entries":
        payload[field].remove(resource)
    else:
        del payload[field][resource]
    if major in (150, 154):
        with pytest.raises(macos_package.MacOSRuntimeIdentityError, match="missing.*resources.pak"):
            macos_package.parse_macos_runtime_identity_payload(payload)
    else:
        macos_package.parse_macos_runtime_identity_payload(payload)


def test_macos_runtime_icon_validation_requires_declared_readable_resource(tmp_path: Path) -> None:
    app = tmp_path / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    _write_macos_runtime_app(app)
    icon_path = app.joinpath(*macos_package.MACOS_RUNTIME_ICON_RELATIVE_PATH)
    info_plist = app.joinpath(*macos_package.MACOS_INFO_PLIST)

    assert macos_package.validate_macos_runtime_app_icon(app)

    icon_path.write_bytes(b"")
    assert not macos_package.validate_macos_runtime_app_icon(app)

    icon_path.write_bytes(b"icns")
    payload = plistlib.loads(info_plist.read_bytes())
    payload["CFBundleIconFile"] = "wrong.icns"
    info_plist.write_bytes(plistlib.dumps(payload))
    assert not macos_package.validate_macos_runtime_app_icon(app)


def _write_runtime_executable(path: Path, payload: bytes = b"runtime") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    path.chmod(0o755)


def _macos_identity_expectation(protocol: int) -> macos_package.MacOSRuntimeIdentityExpectation:
    expected = macos_package.expected_macos_runtime_identity()
    return macos_package.MacOSRuntimeIdentityExpectation(
        cef_version=expected.cef_version,
        chromium_version=expected.chromium_version,
        web_protocol=protocol,
        bridge_abi=expected.bridge_abi,
    )


def _write_macos_runtime_identity(app: Path, *, protocol: int) -> None:
    file_hashes = {
        relative_path: sha256_file(app / Path(relative_path))
        for relative_path in macos_package.MACOS_RUNTIME_HASH_CHECK_ENTRIES
    }
    payload = macos_package.create_macos_runtime_identity_payload(
        nexus_web_ui_version="9.9.9",
        runtime_version="local-debug",
        build_kind="debug",
        file_sha256=file_hashes,
        built_from_commit="abc123",
        built_at_utc="2026-06-30T08:00:00Z",
        expectation=_macos_identity_expectation(protocol),
    )
    from qa.tests.runtime._runtime_fixtures import _write_macos_build_proofs

    _write_macos_build_proofs(app, payload)
    identity_path = macos_package.macos_runtime_identity_path(app)
    identity_path.parent.mkdir(parents=True, exist_ok=True)
    identity_path.write_text(stable_json_file_text(payload), encoding="utf-8")


def _write_macos_runtime_app(
    app: Path,
    *,
    protocol: int = CURRENT_WEB_PROTOCOL,
    cef_magic: bytes = b"\xfe\xed\xfa\xcf",
) -> None:
    app.mkdir(parents=True, exist_ok=True)
    info_plist = app.joinpath(*macos_package.MACOS_INFO_PLIST)
    info_plist.parent.mkdir(parents=True, exist_ok=True)
    info_plist.write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": macos_package.MACOS_RUNTIME_BUNDLE_IDENTIFIER,
                "CFBundleIconFile": MACOS_RUNTIME_ICON_FILE_NAME,
                "CFBundleName": macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME,
                macos_package.MACOS_WEB_PROTOCOL_PLIST_KEY: protocol,
            }
        )
    )
    icon_path = app.joinpath(*macos_package.MACOS_RUNTIME_ICON_RELATIVE_PATH)
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    icon_path.write_bytes(b"icns")
    for executable_parts in macos_package.MACOS_REQUIRED_EXECUTABLES:
        _write_runtime_executable(app.joinpath(*executable_parts))
    cef_framework = app.joinpath(*macos_package.MACOS_CEF_FRAMEWORK)
    cef_framework.mkdir(parents=True, exist_ok=True)
    _write_runtime_executable(app.joinpath(*macos_package.MACOS_CEF_FRAMEWORK_EXECUTABLE), cef_magic)
    for relative_path in macos_package.MACOS_RUNTIME_REQUIRED_ENTRIES:
        path = app / Path(relative_path)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(relative_path.encode("utf-8"))
    _write_macos_runtime_identity(app, protocol=protocol)


def _publish_public_macos_runtime(
    layout: public_runtime.PublicRuntimePackageLayout,
    *,
    package_id: str = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-alpha01",
) -> Path:
    app = layout.package_root(package_id)
    _write_macos_runtime_app(app)
    public_runtime.write_ready_sentinel(layout, package_id, written_at_unix_ms=123456)
    public_runtime.write_current_pointer(layout, package_id, written_at_unix_ms=123789)
    return app


def test_package_facade_exports_only_public_runtime_lookup() -> None:
    assert runtime_package.__all__ == [
        "RuntimePackageCheck",
        "check_runtime_package",
    ]
    assert package_discovery.__all__ == [
        "RuntimePackageCheck",
        "check_runtime_package",
    ]
    assert RuntimePackageCheck.__name__ == "RuntimePackageCheck"
    assert callable(check_runtime_package)


def test_package_metadata_import_keeps_discovery_lazy() -> None:
    script = (
        "import sys\n"
        "from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL\n"
        "assert isinstance(CURRENT_WEB_PROTOCOL, int)\n"
        "assert 'nexus_web.runtime.availability.package.discovery' not in sys.modules\n"
    )

    result = subprocess.run((sys.executable, "-c", script), check=False, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_package_facade_rejects_retired_manual_selection_exports() -> None:
    retired_exports = (
        "selected_" + "runtime_package_path",
        "remember_selected_" + "runtime_package_path",
        "remember_and_check_" + "runtime_package",
    )
    script = (
        "import nexus_web.runtime.availability.package as package\n"
        f"for name in {retired_exports!r}:\n"
        "    try:\n"
        "        getattr(package, name)\n"
        "    except AttributeError:\n"
        "        pass\n"
        "    else:\n"
        "        raise AssertionError(name)\n"
    )

    result = subprocess.run((sys.executable, "-c", script), check=False, capture_output=True, text=True)

    assert result.returncode == 0, result.stderr


def test_public_runtime_layout_uses_home_root_not_config_data_or_cache(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("NEXUS_WEB_UI_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NEXUS_WEB_UI_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: home)

    mac_layout = public_runtime.runtime_package_layout_for_platform(_macos_layout())
    windows_layout = public_runtime.runtime_package_layout_for_platform(_windows_layout())
    intel_layout = NativeBridgePlatform(
        platform_name="macos",
        arch="x64",
        bridge_abi=3,
        bridge_filename="libnexus_web_bridge_macos_x64.dylib",
    )

    assert mac_layout is not None
    assert windows_layout is not None
    assert public_runtime.runtime_package_layout_for_platform(intel_layout) is None
    for layout, slug in ((mac_layout, "macos-arm64"), (windows_layout, "windows-x64")):
        layout.root.mkdir(parents=True)
        assert layout.root.samefile(home / "runtime" / "packages" / slug / "v1")
    assert mac_layout.current_pointer_path == mac_layout.root / "current.json"
    assert mac_layout.lock_path == mac_layout.root / "install.lock"
    assert mac_layout.version_dir("pkg1") == mac_layout.root / "versions" / "pkg1"
    assert mac_layout.package_root("pkg1") == mac_layout.root / "versions" / "pkg1" / "NexusWebUIRuntime.app"
    assert windows_layout.package_root("pkg1") == windows_layout.root / "versions" / "pkg1" / "nexus_web_ui_runtime"


def test_public_runtime_package_and_install_ids_are_unique_safe_directories(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    now = datetime(2026, 6, 30, 8, 0, tzinfo=timezone.utc)

    first = public_runtime.generate_runtime_package_id(
        layout,
        runtime_version="debug build",
        now=now,
        entropy="alpha01",
    )
    second = public_runtime.generate_runtime_package_id(
        layout,
        runtime_version="debug build",
        now=now,
        entropy="beta02",
    )
    install_id = public_runtime.generate_runtime_install_id(layout, now=now, entropy="stage01")

    assert first != second
    assert public_runtime.validate_runtime_package_id(first) == first
    assert public_runtime.validate_runtime_install_id(install_id) == install_id
    assert first.startswith("nexus-web-ui-runtime-macos-arm64-debug-build-20260630T080000Z-")
    assert install_id == "install-macos-arm64-20260630T080000Z-stage01"


@pytest.mark.parametrize(
    "unsafe_id",
    (
        "",
        ".hidden",
        "bad/name",
        r"bad\name",
        "C:bad",
        "../bad",
        "bad-",
        "x" * 129,
    ),
)
def test_public_runtime_rejects_unsafe_directory_ids(unsafe_id: str) -> None:
    with pytest.raises(ValueError):
        public_runtime.validate_runtime_package_id(unsafe_id)
    with pytest.raises(ValueError):
        public_runtime.validate_runtime_install_id(unsafe_id)


@pytest.mark.parametrize(
    "pointer_bytes",
    (
        b"{broken",
        b"[]",
        b'{"schema_version":1,"package_id":"../escape"}',
        b"\xff",
        b"[" * 20_000 + b"]" * 20_000,
        b'{"schema_version":' + b"9" * 10_000 + b"}",
    ),
    ids=("invalid-json", "non-object", "unsafe-package-id", "invalid-utf8", "excessive-nesting", "oversized-int"),
)
def test_public_runtime_current_pointer_reports_missing_and_corrupt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    pointer_bytes: bytes,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())

    missing = public_runtime.resolve_current_runtime_package(layout)
    assert missing.status == WebRuntimePackageStatus.MISSING
    assert missing.provider == "public"

    layout.current_pointer_path.parent.mkdir(parents=True)
    layout.current_pointer_path.write_bytes(pointer_bytes)

    corrupt = public_runtime.resolve_current_runtime_package(layout)
    assert corrupt.status == WebRuntimePackageStatus.CORRUPT
    assert "公共运行包安装状态损坏" in corrupt.message
    assert corrupt.package_id is None
    assert corrupt.version_dir is None


@pytest.mark.parametrize("dangling_link", [False, True], ids=("directory", "dangling-link"))
def test_public_runtime_reports_a_non_file_current_pointer_as_corrupt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    dangling_link: bool,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    pointer = layout.current_pointer_path
    pointer.parent.mkdir(parents=True)
    if dangling_link:
        try:
            pointer.symlink_to(pointer.with_name("absent.json"))
        except OSError as exc:
            pytest.skip(f"symlink unavailable on this filesystem: {exc}")
    else:
        pointer.mkdir()

    result = public_runtime.resolve_current_runtime_package(layout)

    assert result.status == WebRuntimePackageStatus.CORRUPT
    assert "current.json" in result.message


def test_public_runtime_current_pointer_requires_target_and_ready_sentinel(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-alpha01"

    public_runtime.atomic_write_json(layout.current_pointer_path, public_runtime.current_pointer_payload(package_id))

    dangling = public_runtime.resolve_current_runtime_package(layout)
    assert dangling.status == WebRuntimePackageStatus.CORRUPT
    assert dangling.package_id == package_id

    package_root = layout.package_root(package_id)
    package_root.mkdir(parents=True)
    missing_ready = public_runtime.resolve_current_runtime_package(layout)
    assert missing_ready.status == WebRuntimePackageStatus.CORRUPT
    assert missing_ready.ready_path == layout.ready_path(package_id)

    public_runtime.write_ready_sentinel(layout, package_id, written_at_unix_ms=123456)
    public_runtime.write_current_pointer(layout, package_id, written_at_unix_ms=123789)

    ready = public_runtime.resolve_current_runtime_package(layout)
    assert ready.status == WebRuntimePackageStatus.AVAILABLE
    assert ready.package_root == package_root
    assert json.loads(layout.current_pointer_path.read_text(encoding="utf-8")) == {
        "package_id": package_id,
        "schema_version": 1,
        "written_at_unix_ms": 123789,
    }
    assert json.loads(layout.ready_path(package_id).read_text(encoding="utf-8")) == {
        "package_id": package_id,
        "schema_version": 1,
        "written_at_unix_ms": 123456,
    }


def test_public_runtime_install_paths_reject_escape_and_symlink(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    public_runtime.validate_runtime_install_tree_path(layout.versions_dir / "safe", root=layout.root)

    with pytest.raises(ValueError):
        public_runtime.validate_runtime_install_tree_path(layout.root.parent / "escape", root=layout.root)

    outside = tmp_path / "outside"
    outside.mkdir()
    link = layout.versions_dir / "link"
    link.parent.mkdir(parents=True)
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink unavailable on this filesystem: {exc}")

    with pytest.raises(ValueError):
        public_runtime.validate_runtime_install_tree_path(link / "pkg", root=layout.root)


@pytest.mark.parametrize("loop", [False, True], ids=("outside-root", "loop"))
def test_public_runtime_current_pointer_rejects_symlinked_version_dir(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    loop: bool,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-alpha01"
    outside_version = tmp_path / "outside-version"
    outside_version.mkdir()
    (outside_version / "NexusWebUIRuntime.app").mkdir()
    layout.versions_dir.mkdir(parents=True)
    try:
        version_dir = layout.version_dir(package_id)
        version_dir.symlink_to(version_dir if loop else outside_version, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink unavailable on this filesystem: {exc}")

    public_runtime.atomic_write_json(layout.current_pointer_path, public_runtime.current_pointer_payload(package_id))

    result = public_runtime.resolve_current_runtime_package(layout)
    assert result.status == WebRuntimePackageStatus.CORRUPT
    assert "路径不安全" in result.message
    with pytest.raises(ValueError):
        public_runtime.write_ready_sentinel(layout, package_id)


def test_runtime_package_lookup_ignores_legacy_sources_when_public_pointer_missing(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    native_layout = _macos_layout()
    _use_lightweight_layout(monkeypatch, native_layout)
    _public_layout_for_tmp_home(monkeypatch, tmp_path / "home", native_layout)
    web_root = tmp_path / "extension" / "nexus_web"
    web_root.mkdir(parents=True)
    monkeypatch.setattr(macos_package, "ensure_runtime_data_root", lambda: tmp_path / "data")

    local_lab_app = tmp_path / "extension" / "CEF" / "Mac" / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    bundled_app = (
        web_root
        / "bundles"
        / native_layout.platform_name
        / native_layout.arch
        / "helper"
        / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    )
    for app in (local_lab_app, bundled_app):
        _write_macos_runtime_app(app)
    old_config = tmp_path / "home" / "config" / "runtime_package.json"
    old_config.parent.mkdir(parents=True)
    old_payload: dict[str, JSONValue] = {"selected_" + "package_path": str(local_lab_app)}
    old_config.write_text(stable_json_file_text(old_payload), encoding="utf-8")

    result = check_runtime_package(web_root, native_layout)
    lightweight = probe_lightweight_availability(web_root)

    assert result.info.status == WebRuntimePackageStatus.MISSING
    assert result.info.provider == "public"
    assert "公共" in result.info.message
    assert lightweight.available is False
    assert lightweight.status == WebRuntimeAvailabilityStatus.RUNTIME_PACKAGE_MISSING
    assert lightweight.runtime_package is not None
    assert lightweight.runtime_package.status == WebRuntimePackageStatus.MISSING
    assert lightweight.runtime_package.provider == "public"


def test_runtime_package_lookup_validates_public_current_package(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    native_layout = _macos_layout()
    _use_lightweight_layout(monkeypatch, native_layout)
    public_layout = _public_layout_for_tmp_home(monkeypatch, tmp_path / "home", native_layout)
    web_root = tmp_path / "extension" / "nexus_web"
    web_root.mkdir(parents=True)
    monkeypatch.setattr(macos_package, "ensure_runtime_data_root", lambda: tmp_path / "data")
    app = _publish_public_macos_runtime(public_layout)

    result = check_runtime_package(web_root, native_layout)
    lightweight = probe_lightweight_availability(web_root)

    assert result.info.status == WebRuntimePackageStatus.AVAILABLE
    assert result.info.provider == "public"
    assert result.info.package_path == str(app)
    assert lightweight.available is True
    assert lightweight.runtime_package is not None
    assert lightweight.runtime_package.provider == "public"
    assert lightweight.runtime_package.package_path == str(app)


def test_runtime_package_lookup_reports_corrupt_public_pointer_without_fallback(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    native_layout = _macos_layout()
    _use_lightweight_layout(monkeypatch, native_layout)
    public_layout = _public_layout_for_tmp_home(monkeypatch, tmp_path / "home", native_layout)
    web_root = tmp_path / "extension" / "nexus_web"
    web_root.mkdir(parents=True)
    fallback_app = tmp_path / "extension" / "CEF" / "Mac" / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    _write_macos_runtime_app(fallback_app)
    package_id = "nexus-web-ui-runtime-macos-arm64-debug-20260630T080000Z-alpha01"
    public_runtime.atomic_write_json(
        public_layout.current_pointer_path, public_runtime.current_pointer_payload(package_id)
    )

    result = check_runtime_package(web_root, native_layout)
    lightweight = probe_lightweight_availability(web_root)

    assert result.info.status == WebRuntimePackageStatus.CORRUPT
    assert result.info.provider == "public"
    assert "公共运行包安装状态损坏" in result.info.message
    assert lightweight.available is False
    assert lightweight.blockers[0].code == WebRuntimeBlockerCode.RUNTIME_PACKAGE_CORRUPT


def test_public_runtime_install_lock_serializes_between_processes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    started = tmp_path / "started.txt"
    acquired = tmp_path / "acquired.txt"
    script = (
        "from pathlib import Path\n"
        "from nexus_web.runtime.availability.package.file_lock import SystemFileLock\n"
        f"Path({str(started)!r}).write_text('started', encoding='utf-8')\n"
        f"with SystemFileLock(Path({str(layout.lock_path)!r})):\n"
        f"    Path({str(acquired)!r}).write_text('acquired', encoding='utf-8')\n"
    )

    process: subprocess.Popen[bytes] | None = None
    try:
        with SystemFileLock(layout.lock_path):
            process = subprocess.Popen((sys.executable, "-c", script))
            deadline = time.monotonic() + 5
            while not started.exists() and time.monotonic() < deadline:
                time.sleep(0.01)
            assert started.exists()
            assert not acquired.exists()
        return_code = process.wait(timeout=5)
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
    assert return_code == 0
    assert acquired.read_text(encoding="utf-8") == "acquired"


def test_public_runtime_probe_blocks_on_install_pending_marker(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    native_layout = _macos_layout()
    _use_lightweight_layout(monkeypatch, native_layout)
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path / "home", native_layout)
    _publish_public_macos_runtime(layout)
    layout.root.joinpath(public_runtime.INSTALL_PENDING_FILENAME).write_text(
        '{"schema_version": 1}\n', encoding="utf-8"
    )

    resolution = public_runtime.resolve_current_runtime_package(layout)
    lightweight = probe_lightweight_availability(tmp_path)

    assert resolution.status == WebRuntimePackageStatus.CORRUPT
    assert "安装尚未收尾" in resolution.message
    assert lightweight.available is False
    assert lightweight.blockers[0].code == WebRuntimeBlockerCode.RUNTIME_PACKAGE_CORRUPT


def test_public_runtime_probe_requires_single_current_version(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    native_layout = _macos_layout()
    _use_lightweight_layout(monkeypatch, native_layout)
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path / "home", native_layout)
    _publish_public_macos_runtime(layout)
    stale = layout.version_dir("nexus-web-ui-runtime-macos-arm64-debug-20260630T070000Z-stale001")
    stale.mkdir(parents=True)

    resolution = public_runtime.resolve_current_runtime_package(layout)

    assert resolution.status == WebRuntimePackageStatus.CORRUPT
    assert "非当前版本" in resolution.message

    shutil.rmtree(stale)
    layout.versions_dir.joinpath(".DS_Store").write_bytes(b"finder metadata")

    allowed = public_runtime.resolve_current_runtime_package(layout)

    assert allowed.status == WebRuntimePackageStatus.AVAILABLE


def test_system_file_lock_non_blocking_acquire_reports_contention(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    holder = SystemFileLock(layout.lock_path, diagnostics={"pid": 123, "schema_version": 1})
    contender = SystemFileLock(layout.lock_path)
    assert holder.acquire(blocking=False) is True
    assert holder.held
    try:
        assert contender.acquire(blocking=False) is False
        assert not contender.held
    finally:
        holder.release()
    assert not holder.held
    assert json.loads(layout.lock_path.read_text(encoding="utf-8"))["pid"] == 123
    assert contender.acquire(blocking=False) is True
    contender.release()


def test_system_file_lock_probe_does_not_rewrite_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    owner = SystemFileLock(layout.lock_path, diagnostics={"pid": 123, "schema_version": 1})
    owner.acquire()
    owner.release()
    original = layout.lock_path.read_bytes()

    probe = SystemFileLock(layout.lock_path, write_diagnostics=False)
    assert probe.acquire(blocking=False) is True
    probe.release()

    assert layout.lock_path.read_bytes() == original


def test_system_file_lock_contention_serializes_between_processes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _public_layout_for_tmp_home(monkeypatch, tmp_path, _macos_layout())
    attempt = tmp_path / "attempt.json"
    script = (
        "import json\n"
        "from pathlib import Path\n"
        "from nexus_web.runtime.availability.package.file_lock import SystemFileLock\n"
        f"lock = SystemFileLock(Path({str(layout.lock_path)!r}))\n"
        f"Path({str(attempt)!r}).write_text(json.dumps(lock.acquire(blocking=False)), encoding='utf-8')\n"
    )

    with SystemFileLock(layout.lock_path):
        subprocess.run((sys.executable, "-c", script), check=True)
        assert json.loads(attempt.read_text(encoding="utf-8")) is False

    subprocess.run((sys.executable, "-c", script), check=True)
    assert json.loads(attempt.read_text(encoding="utf-8")) is True


def test_macos_helper_app_from_candidate_accepts_common_inputs(tmp_path: Path) -> None:
    app = tmp_path / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    executable = app.joinpath(*macos_package.MACOS_RUNTIME_EXECUTABLE)
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"runtime")

    assert macos_package.helper_app_from_candidate(app) == app
    assert macos_package.helper_app_from_candidate(tmp_path) == app
    assert macos_package.helper_app_from_candidate(executable) == app


@pytest.mark.parametrize(
    "magic",
    (
        b"\xca\xfe\xba\xbe",
        b"\xbe\xba\xfe\xca",
        b"\xca\xfe\xba\xbf",
        b"\xbf\xba\xfe\xca",
        b"\xfe\xed\xfa\xce",
        b"\xce\xfa\xed\xfe",
        b"\xfe\xed\xfa\xcf",
        b"\xcf\xfa\xed\xfe",
    ),
)
def test_is_macho_binary_accepts_supported_headers(tmp_path: Path, magic: bytes) -> None:
    binary = tmp_path / "Chromium Embedded Framework"
    binary.write_bytes(magic + b"payload")

    assert macos_package.is_macho_binary(binary)


def test_is_macho_binary_rejects_unreadable_or_unknown_headers(tmp_path: Path) -> None:
    unknown = tmp_path / "not-mach-o"
    unknown.write_bytes(b"NOPE")

    assert not macos_package.is_macho_binary(unknown)
    assert not macos_package.is_macho_binary(tmp_path / "missing")


def test_verify_macos_helper_accepts_synthetic_runtime_app(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = tmp_path / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    _write_macos_runtime_app(app)
    monkeypatch.setattr(macos_package, "ensure_runtime_data_root", lambda: tmp_path / "data")

    result = macos_package.verify_macos_helper("selected", app, _macos_layout())

    assert result.info.status == WebRuntimePackageStatus.AVAILABLE
    assert result.info.provider == "selected"
    assert result.info.message == f"{macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME} 已可用于本地 {PRODUCT_NAME} 开发。"


def test_verify_macos_helper_preserves_missing_and_protocol_statuses(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = tmp_path / macos_package.MACOS_RUNTIME_APP_BUNDLE_NAME
    _write_macos_runtime_app(app, protocol=CURRENT_WEB_PROTOCOL - 1)
    monkeypatch.setattr(macos_package, "ensure_runtime_data_root", lambda: tmp_path / "data")

    missing = macos_package.verify_macos_helper("selected", tmp_path / "missing.app", _macos_layout())
    outdated = macos_package.verify_macos_helper("selected", app, _macos_layout())

    assert missing.info.status == WebRuntimePackageStatus.MISSING
    assert outdated.info.status == WebRuntimePackageStatus.UPGRADE_REQUIRED
