from __future__ import annotations

import hashlib
import json
import os
import plistlib
import stat
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Literal

import pytest

from nexus_web.build_scripts._shared.repo import REPO_ROOT
from nexus_web.build_scripts._shared.runtime_inputs import input_digest, input_files, repository_paths
from nexus_web.build_scripts._shared.runtime_licenses import (
    PROJECT_APACHE_FILENAME,
    PROJECT_GPL_FILENAME,
    RUNTIME_LEGAL_FILENAMES,
    RuntimeLicensePackagingError,
    validate_runtime_legal_files,
)
from nexus_web.build_scripts._shared.template_source import render_template
from nexus_web.build_scripts.delivery import build_package
from nexus_web.contracts.json import JSONScalarObject, stable_json_file_text
from nexus_web.identity.build_validation import BuildIdentityError
from nexus_web.identity.runtime import (
    BLENDER_EXTENSION_ID,
    MACOS_RUNTIME_APP_NAME,
    MACOS_RUNTIME_ICON_FILE_NAME,
    WEB_VERSION_TEXT,
    WINDOWS_RUNTIME_DIR_NAME,
)
from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.macos import (
    MACOS_CEF_FRAMEWORK,
    MACOS_CEF_FRAMEWORK_EXECUTABLE,
    MACOS_REQUIRED_EXECUTABLES,
    MACOS_RUNTIME_BUNDLE_IDENTIFIER,
    MACOS_RUNTIME_HASH_CHECK_ENTRIES,
    MACOS_RUNTIME_IDENTITY_RELATIVE_PATH,
    MACOS_RUNTIME_REQUIRED_ENTRIES,
    MACOS_WEB_PROTOCOL_PLIST_KEY,
    create_macos_runtime_identity_payload,
    expected_macos_runtime_identity,
    macos_runtime_identity_path,
)
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.availability.package.windows import (
    WINDOWS_HELPER_EXE_NAME,
    WINDOWS_RUNTIME_IDENTITY_FILENAME,
    WINDOWS_RUNTIME_REQUIRED_ENTRIES,
    create_windows_runtime_identity_payload,
    expected_windows_runtime_identity,
)
from nexus_web.runtime.availability.package.windows_build_proof import (
    WINDOWS_BUILD_PROOF_FILENAME,
    windows_build_id,
)

pytestmark = pytest.mark.usefixtures("runtime_source_archives")

_EXPECTED_EXTENSION_LICENSE_BOUNDARY_FILES = frozenset(
    {
        "LICENSE",
        "NOTICE.md",
        "THIRD_PARTY_LICENSES.md",
        "nexus_web/LICENSE",
        "nexus_web/NOTICE.md",
        "nexus_web/THIRD_PARTY_LICENSES.md",
        "nexus_web/native/symbols/blender_pdb_resolver/THIRD_PARTY_LICENSES.md",
    }
)


@pytest.fixture(autouse=True)
def fixture_native_source(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.build_scripts.macos import build_proof

    def accept_fixture_source(_app: Path, **_kwargs: object) -> None:
        return None

    # Synthetic apps exercise delivery layout; native-source checks have dedicated proof tests.
    monkeypatch.setattr(build_proof, "validate_macos_proof_source", accept_fixture_source)


def test_internal_test_package_default_output_is_desktop() -> None:
    assert build_package._DEFAULT_OUTPUT_ROOT == Path.home() / "Desktop"


def test_distribution_package_requires_complete_runtime_legal_files(tmp_path: Path) -> None:
    license_dir = tmp_path / "licenses"
    license_dir.mkdir()
    for filename in RUNTIME_LEGAL_FILENAMES:
        (license_dir / filename).write_text(filename, encoding="utf-8")

    validate_runtime_legal_files(license_dir)
    (license_dir / RUNTIME_LEGAL_FILENAMES[0]).unlink()

    with pytest.raises(RuntimeLicensePackagingError, match=RUNTIME_LEGAL_FILENAMES[0]):
        validate_runtime_legal_files(license_dir)

    (license_dir / RUNTIME_LEGAL_FILENAMES[0]).write_text("", encoding="utf-8")
    with pytest.raises(RuntimeLicensePackagingError, match=RUNTIME_LEGAL_FILENAMES[0]):
        validate_runtime_legal_files(license_dir)


@pytest.mark.parametrize("apache_contents", (None, b"", b"arbitrary text", "COPYING"))
def test_new_runtime_rejects_incorrect_apache_license(
    tmp_path: Path, apache_contents: bytes | Literal["COPYING"] | None
) -> None:
    license_dir = tmp_path / "licenses"
    license_dir.mkdir()
    for filename in RUNTIME_LEGAL_FILENAMES:
        (license_dir / filename).write_text(filename, encoding="utf-8")
    gpl = (REPO_ROOT / "COPYING").read_bytes()
    (license_dir / PROJECT_GPL_FILENAME).write_bytes(gpl)
    if apache_contents is not None:
        (license_dir / PROJECT_APACHE_FILENAME).write_bytes(gpl if apache_contents == "COPYING" else apache_contents)
    with pytest.raises(RuntimeLicensePackagingError, match=PROJECT_APACHE_FILENAME):
        validate_runtime_legal_files(license_dir, apache_repo_root=REPO_ROOT)

    (license_dir / PROJECT_APACHE_FILENAME).write_bytes((REPO_ROOT / "nexus_web/LICENSE").read_bytes())
    validate_runtime_legal_files(license_dir, apache_repo_root=REPO_ROOT)


@pytest.mark.parametrize("platform_name", ("macos", "windows"))
def test_distribution_package_rejects_runtime_without_legal_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    platform_name: str,
) -> None:
    output_root = tmp_path / "out"
    if platform_name == "macos":

        def accept_test_signature(_path: Path, **_kwargs: object) -> None:
            return None

        runtime_root = tmp_path / MACOS_RUNTIME_APP_NAME
        _write_fake_macos_runtime_app(runtime_root)
        monkeypatch.setattr(build_package, "_validate_macos_runtime_signature", accept_test_signature)
        builder = build_package.build_macos_distribution_package
    else:
        runtime_root = tmp_path / WINDOWS_RUNTIME_DIR_NAME
        _write_fake_windows_runtime_dir(runtime_root)
        (runtime_root / "licenses" / RUNTIME_LEGAL_FILENAMES[0]).unlink()
        builder = build_package.build_windows_distribution_package

    with pytest.raises(build_package.PackageBuildError, match=RUNTIME_LEGAL_FILENAMES[0]):
        builder(output_root=output_root, runtime_package_root=runtime_root)

    assert not output_root.exists()


def test_internal_package_rejects_stale_generated_websdk(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(build_package, "websdk_outputs_are_current", lambda: False)

    output = tmp_path / "extension.zip"
    with pytest.raises(build_package.PackageBuildError, match="Generated Web SDK files are stale"):
        build_package._write_extension_zip(output, manifest={})

    assert not output.exists()


@pytest.mark.parametrize("platform_name", ("macos", "windows"))
def test_failed_framework_identity_removes_only_this_package_candidate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, platform_name: str
) -> None:
    runtime = tmp_path / (MACOS_RUNTIME_APP_NAME if platform_name == "macos" else WINDOWS_RUNTIME_DIR_NAME)
    if platform_name == "macos":
        _write_fake_macos_runtime_app(runtime)
        builder = build_package.build_macos_internal_test_package
        directory = build_package._DEFAULT_MACOS_PACKAGE_DIR_NAME
    else:
        _write_fake_windows_runtime_dir(runtime)
        builder = build_package.build_windows_internal_test_package
        directory = build_package._DEFAULT_WINDOWS_PACKAGE_DIR_NAME
    output = tmp_path / "deliveries"
    existing = output / directory
    existing.mkdir(parents=True)
    (existing / "keep").write_text("existing delivery")

    def reject(zip_path: Path, *, manifest: object) -> None:
        raise BuildIdentityError("stale identity")

    monkeypatch.setattr(build_package, "_write_extension_zip", reject)
    with pytest.raises(build_package.PackageBuildError, match="stale identity"):
        builder(output_root=output, runtime_package_root=runtime)
    assert list(output.iterdir()) == [existing]
    assert (existing / "keep").read_text() == "existing delivery"


def test_build_template_replacement_values_may_contain_placeholder_like_text() -> None:
    assert render_template("value=__VALUE__\n", {"__VALUE__": "__LITERAL_VALUE__"}) == "value=__LITERAL_VALUE__\n"


def test_build_template_requires_the_exact_single_use_placeholder_set() -> None:
    with pytest.raises(ValueError, match="placeholder mismatch"):
        render_template("value=__VALUE__\n", {})
    with pytest.raises(ValueError, match="occurs 2 times"):
        render_template("__VALUE__ __VALUE__\n", {"__VALUE__": "value"})


def _write_fake_macos_runtime_app(path: Path, *, release_version: str = WEB_VERSION_TEXT) -> None:
    info_plist = path / "Contents" / "Info.plist"
    path.mkdir(parents=True, exist_ok=True)
    info_plist.parent.mkdir(parents=True, exist_ok=True)
    info_plist.write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": MACOS_RUNTIME_BUNDLE_IDENTIFIER,
                "CFBundleIconFile": MACOS_RUNTIME_ICON_FILE_NAME,
                "CFBundleName": MACOS_RUNTIME_APP_NAME,
                MACOS_WEB_PROTOCOL_PLIST_KEY: CURRENT_WEB_PROTOCOL,
            }
        )
    )
    icon_path = path / "Contents" / "Resources" / MACOS_RUNTIME_ICON_FILE_NAME
    icon_path.parent.mkdir(parents=True, exist_ok=True)
    icon_path.write_bytes(b"icns")
    for executable_parts in MACOS_REQUIRED_EXECUTABLES:
        executable = path.joinpath(*executable_parts)
        executable.parent.mkdir(parents=True, exist_ok=True)
        executable.write_bytes(b"\xfe\xed\xfa\xcf")
        executable.chmod(0o755)
    cef_framework = path.joinpath(*MACOS_CEF_FRAMEWORK)
    cef_framework.mkdir(parents=True, exist_ok=True)
    cef_executable = path.joinpath(*MACOS_CEF_FRAMEWORK_EXECUTABLE)
    cef_executable.parent.mkdir(parents=True, exist_ok=True)
    cef_executable.write_bytes(b"\xfe\xed\xfa\xcf")
    cef_executable.chmod(0o755)
    for relative_path in MACOS_RUNTIME_REQUIRED_ENTRIES:
        entry = path / Path(relative_path)
        if not entry.exists():
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.write_bytes(relative_path.encode("utf-8"))
    file_hashes = {
        relative_path: sha256_file(path / Path(relative_path)) for relative_path in MACOS_RUNTIME_HASH_CHECK_ENTRIES
    }
    payload = create_macos_runtime_identity_payload(
        nexus_web_ui_version=release_version,
        runtime_version="local-debug",
        build_kind="debug",
        file_sha256=file_hashes,
        built_from_commit="abc123",
        built_at_utc="2026-06-30T08:00:00Z",
        expectation=expected_macos_runtime_identity(),
    )
    from qa.tests.runtime._runtime_fixtures import _write_macos_build_proofs

    _write_macos_build_proofs(path, payload)
    identity_path = macos_runtime_identity_path(path)
    identity_path.parent.mkdir(parents=True, exist_ok=True)
    identity_path.write_text(stable_json_file_text(payload), encoding="utf-8")


def _write_fake_windows_runtime_dir(path: Path, *, release_version: str = WEB_VERSION_TEXT) -> None:
    from qa.tests.packaging.test_windows_runtime_package import _write_repository_legal_files

    path.mkdir(parents=True, exist_ok=True)
    for relative_path in WINDOWS_RUNTIME_REQUIRED_ENTRIES:
        entry = path / Path(relative_path)
        if relative_path == "locales":
            entry.mkdir(parents=True, exist_ok=True)
        else:
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.write_bytes(relative_path.encode("utf-8"))
    # This fixture exercises the unnumbered legacy runtime with its original licenses.
    _write_repository_legal_files(path / "licenses", godwinmix=False)
    (path / "licenses" / PROJECT_GPL_FILENAME).write_bytes((REPO_ROOT / "COPYING").read_bytes())
    source_identity = "abc123+sha256:" + "a" * 64
    helper_sha256 = sha256_file(path / WINDOWS_HELPER_EXE_NAME)
    helper_library_sha256 = sha256_file(path / "NexusWebUIRuntime.dll")
    external_inputs_sha256 = "b" * 64
    native_inputs_sha256 = input_digest(input_files(REPO_ROOT, "windows", "native", repository_paths(REPO_ROOT)))
    build_proof_payload: JSONScalarObject = {
        "arch": "x64",
        "build_id": windows_build_id(
            source_identity=source_identity,
            source_manifest_sha256="d" * 64,
            native_inputs_sha256=native_inputs_sha256,
            framework_version=release_version,
            external_inputs_sha256=external_inputs_sha256,
            helper_sha256=helper_sha256,
            helper_library_sha256=helper_library_sha256,
            config="Release",
            built_at_utc="2026-06-30T08:00:00Z",
        ),
        "built_at_utc": "2026-06-30T08:00:00Z",
        "cef_input_identity": expected_windows_runtime_identity().cef_version + "+sha256:" + "c" * 64,
        "config": "Release",
        "external_inputs_sha256": external_inputs_sha256,
        "helper_sha256": helper_sha256,
        "helper_library_sha256": helper_library_sha256,
        "platform": "windows",
        "schema_version": 3,
        "native_inputs_sha256": native_inputs_sha256,
        "framework_version": release_version,
        "source_identity": source_identity,
        "source_manifest_sha256": "d" * 64,
    }
    (path / WINDOWS_BUILD_PROOF_FILENAME).write_text(
        stable_json_file_text(build_proof_payload),
        encoding="utf-8",
    )
    file_hashes = {
        entry.relative_to(path).as_posix(): sha256_file(entry) for entry in sorted(path.rglob("*")) if entry.is_file()
    }
    payload = create_windows_runtime_identity_payload(
        nexus_web_ui_version=release_version,
        file_sha256=file_hashes,
        built_from_commit=source_identity,
        built_at_utc="2026-06-30T08:00:00Z",
        expectation=expected_windows_runtime_identity(),
    )
    (path / WINDOWS_RUNTIME_IDENTITY_FILENAME).write_text(stable_json_file_text(payload), encoding="utf-8")


def _current_manifest_version() -> str:
    manifest = build_package._read_manifest(build_package._MANIFEST_PATH)
    return build_package._read_manifest_string(manifest, "version")


def test_macos_internal_test_package_contains_plugin_zip_runtime_and_install_script(tmp_path: Path) -> None:
    runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
    output_root = tmp_path / "out"
    version = _current_manifest_version()
    _write_fake_macos_runtime_app(runtime_app)

    result = build_package.build_macos_internal_test_package(
        output_root=output_root,
        runtime_package_root=runtime_app,
    )

    assert result.package_dir == output_root / "NexusUIWeb-Mac测试包"
    assert result.extension_zip_path is not None
    assert result.extension_zip_path == result.package_dir / f"{BLENDER_EXTENSION_ID}-{version}.zip"
    assert result.extension_zip_path.is_file()
    assert result.runtime_package_root == result.package_dir / MACOS_RUNTIME_APP_NAME
    assert result.runtime_package_root.joinpath("Contents", "MacOS", "NexusWebUIRuntime").is_file()
    assert result.runtime_package_root.joinpath(*MACOS_RUNTIME_IDENTITY_RELATIVE_PATH).is_file()
    assert result.install_script_path.name == "安装运行包.command"
    if sys.platform != "win32":
        assert result.install_script_path.stat().st_mode & stat.S_IXUSR
    install_script = result.install_script_path.read_text(encoding="utf-8")
    assert MACOS_RUNTIME_ICON_FILE_NAME in install_script
    assert "图标资源为空" in install_script
    assert "__EXPECTED_ICON_FILE_NAME__" not in install_script
    assert result.readme_path.read_text(encoding="utf-8").startswith("# Nexus UI Web Mac 内部测试包")
    assert not (result.package_dir / "插件").exists()
    assert not (result.package_dir / "运行包").exists()

    with zipfile.ZipFile(result.extension_zip_path) as archive:
        names = set(archive.namelist())
        preload = json.loads(archive.read("nexus_web/identity/preload_resources.json"))
        for entry in preload["resources"]:
            body = archive.read("nexus_web/" + entry["path"])
            assert len(body) == entry["byte_length"]
            assert hashlib.sha256(body).hexdigest() == entry["sha256"]

    assert "blender_manifest.toml" in names
    assert "__init__.py" in names
    assert "nexus_web/runtime/availability/package/public_runtime.py" in names
    assert "nexus_web/identity/_release_version.py" in names
    assert "nexus_web/runtime/session/host_port.py" in names
    assert "nexus_web/host/session_port.py" in names
    assert _EXPECTED_EXTENSION_LICENSE_BOUNDARY_FILES <= names
    assert "nexus_web/build_scripts/generators/release_version.py" not in names
    assert "nexus_web/build_scripts/delivery/build_package.py" not in names
    retired_installer_prefix = "nexus_web/" + "runtime" + "_installer/"
    assert not [name for name in names if name.startswith(("CEF/", retired_installer_prefix))]


def test_windows_internal_test_package_contains_plugin_zip_runtime_and_install_script(tmp_path: Path) -> None:
    runtime_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    output_root = tmp_path / "out"
    version = _current_manifest_version()
    _write_fake_windows_runtime_dir(runtime_dir)

    result = build_package.build_windows_internal_test_package(
        output_root=output_root,
        runtime_package_root=runtime_dir,
    )

    assert result.package_dir == output_root / "NexusUIWeb-Windows测试包"
    assert result.extension_zip_path is not None
    assert result.extension_zip_path == result.package_dir / f"{BLENDER_EXTENSION_ID}-{version}.zip"
    assert result.extension_zip_path.is_file()
    assert result.runtime_package_root == result.package_dir / WINDOWS_RUNTIME_DIR_NAME
    assert result.runtime_package_root.joinpath("NexusWebUIRuntime.exe").is_file()
    assert result.runtime_package_root.joinpath(WINDOWS_RUNTIME_IDENTITY_FILENAME).is_file()
    assert result.install_script_path.name == "安装运行包.bat"
    assert result.readme_path.read_text(encoding="utf-8").startswith("# Nexus UI Web Windows 内部测试包")
    assert not (result.package_dir / "插件").exists()
    assert not (result.package_dir / "运行包").exists()

    with zipfile.ZipFile(result.extension_zip_path) as archive:
        names = set(archive.namelist())
        preload = json.loads(archive.read("nexus_web/identity/preload_resources.json"))
        for entry in preload["resources"]:
            body = archive.read("nexus_web/" + entry["path"])
            assert len(body) == entry["byte_length"]
            assert hashlib.sha256(body).hexdigest() == entry["sha256"]

    assert "blender_manifest.toml" in names
    assert "__init__.py" in names
    assert "nexus_web/runtime/availability/package/public_runtime.py" in names
    assert "nexus_web/identity/_release_version.py" in names
    assert "nexus_web/runtime/session/host_port.py" in names
    assert "nexus_web/host/session_port.py" in names
    assert _EXPECTED_EXTENSION_LICENSE_BOUNDARY_FILES <= names
    assert "nexus_web/build_scripts/generators/release_version.py" not in names
    assert "nexus_web/build_scripts/delivery/build_package.py" not in names
    retired_installer_prefix = "nexus_web/" + "runtime" + "_installer/"
    assert not [name for name in names if name.startswith(("CEF/", retired_installer_prefix))]


@pytest.mark.parametrize("platform_name", ("macos", "windows"))
def test_internal_package_preserves_compatible_original_runtime_release(
    tmp_path: Path,
    platform_name: str,
) -> None:
    output_root = tmp_path / "out"
    if platform_name == "macos":
        runtime_root = tmp_path / MACOS_RUNTIME_APP_NAME
        _write_fake_macos_runtime_app(runtime_root, release_version="0.1.0")
        builder = build_package.build_macos_internal_test_package
    else:
        runtime_root = tmp_path / WINDOWS_RUNTIME_DIR_NAME
        _write_fake_windows_runtime_dir(runtime_root, release_version="0.1.0")
        builder = build_package.build_windows_internal_test_package

    before = {p.relative_to(runtime_root): p.read_bytes() for p in runtime_root.rglob("*") if p.is_file()}
    result = builder(output_root=output_root, runtime_package_root=runtime_root)
    after = {
        p.relative_to(result.runtime_package_root): p.read_bytes()
        for p in result.runtime_package_root.rglob("*")
        if p.is_file()
    }
    assert after == before


@pytest.mark.parametrize(
    "field", ("web_protocol", "bridge_abi", "cef_version", "built_from_commit", "nexus_web_ui_version")
)
def test_delivery_rejects_incompatible_or_rewritten_runtime(tmp_path: Path, field: str) -> None:
    runtime_root = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_fake_windows_runtime_dir(runtime_root, release_version="0.1.0")
    identity_path = runtime_root / WINDOWS_RUNTIME_IDENTITY_FILENAME
    identity = json.loads(identity_path.read_text(encoding="utf-8"))
    identity[field] = identity[field] + 1 if type(identity[field]) is int else "different"
    identity_path.write_text(json.dumps(identity), encoding="utf-8")
    with pytest.raises(build_package.PackageBuildError):
        build_package.build_windows_internal_test_package(
            output_root=tmp_path / "out", runtime_package_root=runtime_root
        )
    assert not (tmp_path / "out").exists()


def test_macos_internal_install_script_is_public_runtime_only(tmp_path: Path) -> None:
    runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
    _write_fake_macos_runtime_app(runtime_app)

    result = build_package.build_macos_internal_test_package(
        output_root=tmp_path / "out",
        runtime_package_root=runtime_app,
    )

    script = result.install_script_path.read_text(encoding="utf-8")

    assert "NEXUS_WEB_UI_HOME" in script
    assert "staging" in script
    assert "versions" in script
    assert "current.json" in script
    assert "ready.json" in script
    assert "install.lock" in script
    assert "remove_unpublished_version_dir" in script
    assert "remove_inactive_runtime_versions" in script
    assert "versions 目录没有收敛为单版本" in script
    assert "失败安装残留清理失败" in script
    assert ".install.lock" not in script
    assert "runtime" + "_installer" not in script
    assert "CEF/" not in script
    assert "/Users/" not in script
    assert "\\Users\\" not in script
    assert "Blender" not in script
    assert "SCRIPT_DIR/NexusWebUIRuntime.app" in script
    assert "SCRIPT_DIR/运行包" not in script


def test_windows_internal_install_script_is_public_runtime_only(tmp_path: Path) -> None:
    runtime_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_fake_windows_runtime_dir(runtime_dir)

    result = build_package.build_windows_internal_test_package(
        output_root=tmp_path / "out",
        runtime_package_root=runtime_dir,
    )

    script = result.install_script_path.read_text(encoding="utf-8")

    assert "NEXUS_WEB_UI_HOME" in script
    assert "staging" in script
    assert "versions" in script
    assert "current.json" in script
    assert "ready.json" in script
    assert "install.lock" in script
    assert "NEXUS_WEB_UI_INSTALLER_NO_PAUSE" in script
    assert "运行包复制成功。" in script
    assert "请按任意键退出..." in script
    assert "echo 请按任意键退出..." not in script
    assert "if errorlevel 1 echo Press any key to exit..." in script
    assert "Remove-InactiveRuntimeVersions" in script
    assert "已清理旧运行包版本" in script
    assert "versions 目录没有收敛为单版本" in script
    assert "旧运行包版本清理未完成" not in script
    assert "JSON 旧备份清理失败" in script
    assert "[System.IO.File]::Replace($tempPath, $Path, $backupPath)" in script
    assert "[System.IO.File]::Replace($tempPath, $Path, $null)" not in script
    assert ".install.lock" not in script
    assert "runtime" + "_installer" not in script
    assert "CEF/" not in script
    assert "CEF\\" not in script
    assert "/Users/" not in script
    assert "\\Users\\" not in script
    assert "D:\\Blender" not in script
    assert "Blender" not in script
    assert "Join-Path $ScriptDir $RuntimeDirName" in script
    assert "运行包\\" not in script


def test_macos_internal_test_package_uses_short_collision_suffix(tmp_path: Path) -> None:
    runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
    output_root = tmp_path / "out"
    _write_fake_macos_runtime_app(runtime_app)
    (output_root / "NexusUIWeb-Mac测试包").mkdir(parents=True)

    result = build_package.build_macos_internal_test_package(
        output_root=output_root,
        runtime_package_root=runtime_app,
    )

    assert result.package_dir == output_root / "NexusUIWeb-Mac测试包-2"


def test_windows_internal_test_package_uses_short_collision_suffix(tmp_path: Path) -> None:
    runtime_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    output_root = tmp_path / "out"
    _write_fake_windows_runtime_dir(runtime_dir)
    (output_root / "NexusUIWeb-Windows测试包").mkdir(parents=True)

    result = build_package.build_windows_internal_test_package(
        output_root=output_root,
        runtime_package_root=runtime_dir,
    )

    assert result.package_dir == output_root / "NexusUIWeb-Windows测试包-2"


@pytest.mark.skipif(sys.platform != "darwin", reason="The macOS internal test package CLI requires macOS.")
def test_macos_internal_test_package_cli_builds_to_explicit_output_root(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
    output_root = tmp_path / "out"
    version = _current_manifest_version()
    _write_fake_macos_runtime_app(runtime_app)

    exit_code = build_package.main(
        [
            "--runtime-package",
            str(runtime_app),
            "--output-root",
            str(output_root),
        ]
    )

    package_dir = output_root / "NexusUIWeb-Mac测试包"
    captured = capsys.readouterr()
    assert exit_code == 0
    assert f"Built macOS internal test package: {package_dir}" in captured.out
    assert package_dir.joinpath(f"{BLENDER_EXTENSION_ID}-{version}.zip").is_file()
    assert package_dir.joinpath(MACOS_RUNTIME_APP_NAME).is_dir()
    assert package_dir.joinpath("安装运行包.command").is_file()
    assert package_dir.joinpath("说明.md").is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="The Windows internal test package CLI requires Windows.")
def test_windows_internal_test_package_cli_builds_to_explicit_output_root(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    runtime_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    output_root = tmp_path / "out"
    version = _current_manifest_version()
    _write_fake_windows_runtime_dir(runtime_dir)

    exit_code = build_package.main(
        [
            "--platform",
            "windows",
            "--runtime-package",
            str(runtime_dir),
            "--output-root",
            str(output_root),
        ]
    )

    package_dir = output_root / "NexusUIWeb-Windows测试包"
    captured = capsys.readouterr()
    assert exit_code == 0
    assert f"Built Windows internal test package: {package_dir}" in captured.out
    assert package_dir.joinpath(f"{BLENDER_EXTENSION_ID}-{version}.zip").is_file()
    assert package_dir.joinpath(WINDOWS_RUNTIME_DIR_NAME).is_dir()
    assert package_dir.joinpath("安装运行包.bat").is_file()
    assert package_dir.joinpath("说明.md").is_file()


@pytest.mark.skipif(sys.platform != "darwin", reason="The generated .command installer is macOS-only.")
def test_macos_internal_install_script_installs_to_public_pointer(tmp_path: Path) -> None:
    runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
    public_home = tmp_path / "public-home"
    _write_fake_macos_runtime_app(runtime_app)
    result = build_package.build_macos_internal_test_package(
        output_root=tmp_path / "out",
        runtime_package_root=runtime_app,
    )

    completed = subprocess.run(
        ("zsh", str(result.install_script_path)),
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "NEXUS_WEB_UI_HOME": str(public_home)},
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stderr.strip() == "", completed.stderr
    current_pointer = public_home / "runtime" / "packages" / "macos-arm64" / "v1" / "current.json"
    payload = json.loads(current_pointer.read_text(encoding="utf-8"))
    package_id = payload["package_id"]
    version_dir = current_pointer.parent / "versions" / package_id
    assert version_dir.joinpath("ready.json").is_file()
    assert version_dir.joinpath(MACOS_RUNTIME_APP_NAME, "Contents", "MacOS", "NexusWebUIRuntime").is_file()
    assert version_dir.joinpath(MACOS_RUNTIME_APP_NAME, *MACOS_RUNTIME_IDENTITY_RELATIVE_PATH).is_file()
    assert current_pointer.with_name("install.lock").is_file()
    assert not (public_home / "CEF").exists()


@pytest.mark.skipif(sys.platform != "darwin", reason="The generated .command installer is macOS-only.")
def test_macos_internal_install_script_replaces_pointer_and_prunes_inactive_versions(tmp_path: Path) -> None:
    runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
    public_home = tmp_path / "public-home"
    _write_fake_macos_runtime_app(runtime_app)
    result = build_package.build_macos_internal_test_package(
        output_root=tmp_path / "out",
        runtime_package_root=runtime_app,
    )
    env = {**os.environ, "NEXUS_WEB_UI_HOME": str(public_home)}

    first_completed = subprocess.run(
        ("zsh", str(result.install_script_path)),
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert first_completed.returncode == 0, first_completed.stderr
    assert first_completed.stderr.strip() == "", first_completed.stderr
    current_pointer = public_home / "runtime" / "packages" / "macos-arm64" / "v1" / "current.json"
    first_payload = json.loads(current_pointer.read_text(encoding="utf-8"))

    second_completed = subprocess.run(
        ("zsh", str(result.install_script_path)),
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )

    assert second_completed.returncode == 0, second_completed.stderr
    assert second_completed.stderr.strip() == "", second_completed.stderr
    second_payload = json.loads(current_pointer.read_text(encoding="utf-8"))
    assert second_payload["package_id"] != first_payload["package_id"]
    first_version_dir = current_pointer.parent / "versions" / first_payload["package_id"]
    second_version_dir = current_pointer.parent / "versions" / second_payload["package_id"]
    assert tuple(current_pointer.parent.joinpath("versions").iterdir()) == (second_version_dir,)
    assert not first_version_dir.exists()
    assert second_version_dir.joinpath("ready.json").is_file()
    assert second_version_dir.joinpath(MACOS_RUNTIME_APP_NAME, *MACOS_RUNTIME_IDENTITY_RELATIVE_PATH).is_file()


@pytest.mark.skipif(sys.platform != "win32", reason="The generated .bat installer is Windows-only.")
def test_windows_internal_install_script_installs_to_public_pointer(tmp_path: Path) -> None:
    runtime_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    public_home = tmp_path / "public-home"
    _write_fake_windows_runtime_dir(runtime_dir)
    result = build_package.build_windows_internal_test_package(
        output_root=tmp_path / "out",
        runtime_package_root=runtime_dir,
    )

    completed = subprocess.run(
        ("cmd.exe", "/c", str(result.install_script_path)),
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        text=True,
        env={
            **os.environ,
            "NEXUS_WEB_UI_HOME": str(public_home),
            "NEXUS_WEB_UI_INSTALLER_NO_PAUSE": "1",
        },
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stderr.strip() == "", completed.stderr
    assert "运行包复制成功。" in completed.stdout
    assert "安装完成。请回到 Web 面板点击“重新检测”。" in completed.stdout
    current_pointer = public_home / "runtime" / "packages" / "windows-x64" / "v1" / "current.json"
    payload = json.loads(current_pointer.read_text(encoding="utf-8"))
    package_id = payload["package_id"]
    version_dir = current_pointer.parent / "versions" / package_id
    assert version_dir.joinpath("ready.json").is_file()
    assert version_dir.joinpath(WINDOWS_RUNTIME_DIR_NAME, "NexusWebUIRuntime.exe").is_file()
    assert version_dir.joinpath(WINDOWS_RUNTIME_DIR_NAME, WINDOWS_RUNTIME_IDENTITY_FILENAME).is_file()
    assert current_pointer.with_name("install.lock").is_file()
    assert not (public_home / "CEF").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="The generated .bat installer is Windows-only.")
def test_windows_internal_install_script_replaces_pointer_and_prunes_inactive_versions(tmp_path: Path) -> None:
    runtime_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    public_home = tmp_path / "public-home"
    _write_fake_windows_runtime_dir(runtime_dir)
    result = build_package.build_windows_internal_test_package(
        output_root=tmp_path / "out",
        runtime_package_root=runtime_dir,
    )
    env = {
        **os.environ,
        "NEXUS_WEB_UI_HOME": str(public_home),
        "NEXUS_WEB_UI_INSTALLER_NO_PAUSE": "1",
    }

    first_completed = subprocess.run(
        ("cmd.exe", "/c", str(result.install_script_path)),
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        text=True,
        env=env,
    )
    assert first_completed.returncode == 0, first_completed.stderr
    assert first_completed.stderr.strip() == "", first_completed.stderr
    current_pointer = public_home / "runtime" / "packages" / "windows-x64" / "v1" / "current.json"
    first_payload = json.loads(current_pointer.read_text(encoding="utf-8"))

    second_completed = subprocess.run(
        ("cmd.exe", "/c", str(result.install_script_path)),
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        text=True,
        env=env,
    )

    assert second_completed.returncode == 0, second_completed.stderr
    assert second_completed.stderr.strip() == "", second_completed.stderr
    assert "运行包复制成功。" in second_completed.stdout
    second_payload = json.loads(current_pointer.read_text(encoding="utf-8"))
    assert second_payload["package_id"] != first_payload["package_id"]
    first_version_dir = current_pointer.parent / "versions" / first_payload["package_id"]
    second_version_dir = current_pointer.parent / "versions" / second_payload["package_id"]
    version_dirs = [path for path in current_pointer.parent.joinpath("versions").iterdir() if path.is_dir()]
    assert version_dirs == [second_version_dir]
    assert not first_version_dir.exists()
    assert second_version_dir.joinpath("ready.json").is_file()
    assert second_version_dir.joinpath(WINDOWS_RUNTIME_DIR_NAME, WINDOWS_RUNTIME_IDENTITY_FILENAME).is_file()
    assert not list(current_pointer.parent.glob(".current.json.bak.*"))
    assert not list(current_pointer.parent.glob(".current.json.tmp.*"))
    assert not (public_home / "CEF").exists()


def test_macos_internal_test_package_rejects_wrong_runtime_source(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "NotRuntime.app"
    runtime_dir.mkdir()

    with pytest.raises(build_package.PackageBuildError, match=MACOS_RUNTIME_APP_NAME):
        build_package.build_macos_internal_test_package(
            output_root=tmp_path / "out",
            runtime_package_root=runtime_dir,
        )


def test_macos_internal_test_package_rejects_missing_runtime_icon(tmp_path: Path) -> None:
    runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
    _write_fake_macos_runtime_app(runtime_app)
    (runtime_app / "Contents" / "Resources" / MACOS_RUNTIME_ICON_FILE_NAME).unlink()

    with pytest.raises(build_package.PackageBuildError, match="app icon"):
        build_package.build_macos_internal_test_package(
            output_root=tmp_path / "out",
            runtime_package_root=runtime_app,
        )


def test_windows_internal_test_package_rejects_wrong_runtime_source(tmp_path: Path) -> None:
    runtime_dir = tmp_path / "NotRuntime"
    runtime_dir.mkdir()

    with pytest.raises(build_package.PackageBuildError, match=WINDOWS_RUNTIME_DIR_NAME):
        build_package.build_windows_internal_test_package(
            output_root=tmp_path / "out",
            runtime_package_root=runtime_dir,
        )
