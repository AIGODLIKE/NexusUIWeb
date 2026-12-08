from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus_web.build_scripts.delivery import build_package, install_local_runtime
from nexus_web.build_scripts.generators import release_version
from nexus_web.build_scripts.generators.release_version import ReleaseVersionError
from nexus_web.build_scripts.macos import build_helper
from nexus_web.build_scripts.macos import runtime_transaction as macos_transaction
from nexus_web.build_scripts.windows import package_runtime
from nexus_web.build_scripts.windows import runtime_transaction as windows_transaction
from nexus_web.build_scripts.windows.build_identity import WindowsSourceIdentity
from nexus_web.identity.runtime import HOME_ENV_NAME, WEB_VERSION, WEB_VERSION_TEXT
from nexus_web.native.platforms import NativeBridgePlatform
from nexus_web.provider import registry as provider_registry
from nexus_web.runtime.availability.package.install_model import PublicRuntimeInstallError


def _write_manifest(root: Path, version: str) -> None:
    (root / "blender_manifest.toml").write_text(f'version = "{version}"\n', encoding="utf-8")


def test_release_version_projection_detects_disk_staleness_and_regenerates(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "1.2.3")

    generated = release_version.write_release_version(repo_root=tmp_path)
    assert release_version.assert_release_version_current(repo_root=tmp_path).parts == (1, 2, 3)
    assert 'WEB_VERSION_TEXT: Final = "1.2.3"' in generated.read_text(encoding="utf-8")

    _write_manifest(tmp_path, "1.2.4")
    with pytest.raises(ReleaseVersionError, match="stale"):
        release_version.assert_release_version_current(repo_root=tmp_path)

    release_version.write_release_version(repo_root=tmp_path)
    assert release_version.assert_release_version_current(repo_root=tmp_path).parts == (1, 2, 4)


def test_release_version_projection_rejects_and_repairs_crlf(tmp_path: Path) -> None:
    _write_manifest(tmp_path, "1.2.3")
    version = release_version.read_manifest_release_version(repo_root=tmp_path)
    generated = tmp_path / "nexus_web/identity/_release_version.py"
    generated.parent.mkdir(parents=True)
    generated.write_bytes(release_version.generated_release_version_text(version).replace("\n", "\r\n").encode("utf-8"))

    with pytest.raises(ReleaseVersionError, match="stale"):
        release_version.assert_release_version_current(repo_root=tmp_path)

    release_version.write_release_version(repo_root=tmp_path)
    assert generated.read_bytes() == release_version.generated_release_version_text(version).encode("utf-8")


def test_current_release_projection_drives_runtime_and_provider_identity() -> None:
    version = release_version.assert_release_version_current()

    assert WEB_VERSION_TEXT == version.text
    assert WEB_VERSION == version.parts
    assert provider_registry._web_release_label() == version.text


@pytest.mark.parametrize(
    "version",
    ("1.2", "1.2.3-rc1", "1.2.3+build", "01.2.3", "1.02.3", "1.2.03"),
)
def test_release_version_projection_rejects_nonstable_or_lossy_versions(
    tmp_path: Path,
    version: str,
) -> None:
    _write_manifest(tmp_path, version)

    with pytest.raises(ReleaseVersionError, match="stable MAJOR.MINOR.PATCH"):
        release_version.read_manifest_release_version(repo_root=tmp_path)


def test_release_version_projection_reports_unrepresentable_numeric_component(tmp_path: Path) -> None:
    _write_manifest(tmp_path, f"1.2.{'3' * 5000}")

    with pytest.raises(ReleaseVersionError, match="invalid numeric component"):
        release_version.read_manifest_release_version(repo_root=tmp_path)


def _raise_stale(*_args: object, **_kwargs: object) -> object:
    raise ReleaseVersionError("generated release version is stale")


@pytest.mark.parametrize(
    "builder_name",
    (
        "build_macos_internal_test_package",
        "build_macos_distribution_package",
        "build_windows_internal_test_package",
        "build_windows_distribution_package",
    ),
)
def test_internal_package_build_functions_fail_before_output_when_projection_is_stale(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    builder_name: str,
) -> None:
    monkeypatch.setattr(build_package, "assert_release_version_current", _raise_stale)
    output_root = tmp_path / "output"
    builder = getattr(build_package, builder_name)

    with pytest.raises(build_package.PackageBuildError, match="stale"):
        builder(output_root=output_root, runtime_package_root=tmp_path / "runtime")

    assert not output_root.exists()


def test_windows_package_build_functions_check_projection_before_staging(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def stale_version() -> str:
        raise package_runtime.WindowsRuntimePackagingError("release version is stale")

    monkeypatch.setattr(package_runtime, "_release_version_text", stale_version)
    with pytest.raises(package_runtime.WindowsRuntimePackagingError, match="stale"):
        package_runtime.sync_windows_runtime_metadata(helper_dir=tmp_path / "helper")
    with pytest.raises(package_runtime.WindowsRuntimePackagingError, match="stale"):
        package_runtime.build_windows_runtime_package(
            helper_dir=tmp_path / "helper",
            output_path=tmp_path / "runtime.zip",
        )
    assert not (tmp_path / "runtime.zip").exists()


def test_macos_build_and_publish_entries_check_projection_before_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv(HOME_ENV_NAME, str(tmp_path / "home"))
    monkeypatch.setattr(build_helper, "assert_release_version_current", _raise_stale)
    app = tmp_path / "runtime.app"
    with pytest.raises(ReleaseVersionError, match="stale"):
        build_helper.write_macos_runtime_identity(app=app, config="Debug")
    with pytest.raises(ReleaseVersionError, match="stale"):
        build_helper._install_direct_runtime_app(
            built_app=tmp_path / "built.app",
            output_app=app,
        )
    with pytest.raises(ReleaseVersionError, match="stale"):
        build_helper._install_public_runtime_app(
            built_app=tmp_path / "built.app",
            bridge=tmp_path / "bridge.dylib",
            config="Debug",
        )
    assert not app.exists()

    monkeypatch.setattr(macos_transaction, "assert_release_version_current", _raise_stale)
    with pytest.raises(PublicRuntimeInstallError, match="stale"):
        macos_transaction.publish_macos_runtime_transaction(
            config="Debug",
            built_app=tmp_path / "built.app",
            staged_bridge=tmp_path / "bridge.dylib",
            staged_manifest=tmp_path / "bridge.json",
            bridge_root=tmp_path / "active",
            confirm_runtime=lambda _app: None,
        )
    assert not (tmp_path / "publish").exists()


def test_windows_publish_validation_and_local_installer_check_stale_projection_first(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(windows_transaction, "assert_release_version_current", _raise_stale)
    layout = NativeBridgePlatform(
        platform_name="windows",
        arch="x64",
        bridge_abi=9,
        bridge_filename="bridge.dll",
    )
    source_identity = WindowsSourceIdentity(
        framework_version="0.2.0",
        base_commit="a" * 40,
        content_sha256="b" * 64,
        native_inputs_sha256="b" * 64,
        files=(),
    )
    with pytest.raises(PublicRuntimeInstallError, match="stale"):
        windows_transaction.validate_windows_publish_stage(
            native_layout=layout,
            source_identity=source_identity,
            external_inputs=(),
            runtime_root=tmp_path / "runtime",
            bridge=tmp_path / "bridge.dll",
            bridge_manifest=tmp_path / "bridge.json",
            resolver=tmp_path / "resolver.exe",
        )

    monkeypatch.setattr(install_local_runtime, "assert_release_version_current", _raise_stale)
    assert install_local_runtime.main([]) == 2


def test_macos_publish_rejects_missing_original_build_proof_before_active_output(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.runtime.availability.package.macos_build_proof import proof_path
    from qa.tests.runtime._runtime_fixtures import _write_macos_app

    monkeypatch.setenv(HOME_ENV_NAME, str(tmp_path / "home"))
    built_app = tmp_path / "built" / "NexusWebUIRuntime.app"
    _write_macos_app(built_app)
    proof_path(built_app).unlink()
    with pytest.raises(PublicRuntimeInstallError, match="identity is invalid"):
        macos_transaction.publish_macos_runtime_transaction(
            config="Debug",
            built_app=built_app,
            staged_bridge=tmp_path / "bridge.dylib",
            staged_manifest=tmp_path / "bridge.json",
            bridge_root=tmp_path / "active",
            confirm_runtime=lambda _app: None,
        )
    assert not (tmp_path / "active").exists()
    assert not (tmp_path / "publish").exists()


def test_windows_publish_stage_rejects_old_runtime_release_identity(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def valid_staged_package(**_kwargs: object) -> bool:
        return True

    def old_runtime_identity(_path: Path) -> SimpleNamespace:
        return SimpleNamespace(nexus_web_ui_version="9.9.9")

    monkeypatch.setattr(
        windows_transaction,
        "validate_staged_public_runtime_package",
        valid_staged_package,
    )
    monkeypatch.setattr(
        windows_transaction,
        "load_windows_runtime_identity",
        old_runtime_identity,
    )
    layout = NativeBridgePlatform(
        platform_name="windows",
        arch="x64",
        bridge_abi=9,
        bridge_filename="bridge.dll",
    )
    source_identity = WindowsSourceIdentity(
        framework_version="0.2.0",
        base_commit="a" * 40,
        content_sha256="b" * 64,
        native_inputs_sha256="b" * 64,
        files=(),
    )

    with pytest.raises(PublicRuntimeInstallError, match="does not match blender_manifest"):
        windows_transaction.validate_windows_publish_stage(
            native_layout=layout,
            source_identity=source_identity,
            external_inputs=(),
            runtime_root=tmp_path / "runtime",
            bridge=tmp_path / "bridge.dll",
            bridge_manifest=tmp_path / "bridge.json",
            resolver=tmp_path / "resolver.exe",
        )
