from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web.build_scripts._shared.runtime_licenses import (
    COMMON_LEGAL_FILENAMES,
    GODWINMIX_NOTICES,
    PROJECT_APACHE_FILENAME,
    RUNTIME_LEGAL_FILENAMES,
    RUNTIME_LICENSE_DIR_NAME,
    archive_records,
)
from nexus_web.build_scripts.macos import build_helper, package_runtime
from nexus_web.identity.runtime import MACOS_RUNTIME_APP_NAME
from nexus_web.runtime.availability.package import macos as macos_package
from nexus_web.runtime.availability.package.metadata import (
    CURRENT_WEB_PROTOCOL,
    runtime_release_relative_path,
    write_runtime_release,
)
from qa.tests.runtime._runtime_fixtures import _write_macos_app, _zip_tree


def _write_structural_zip(
    zip_path: Path,
    *,
    extra_members: tuple[str, ...] = (),
    missing_member: str | None = None,
    empty_legal: str | None = None,
    legal_names: tuple[str, ...] = RUNTIME_LEGAL_FILENAMES,
    release: str | None = None,
) -> None:
    prefix = f"{MACOS_RUNTIME_APP_NAME}/"
    identity_relative = macos_package.macos_runtime_identity_path(Path(MACOS_RUNTIME_APP_NAME)).relative_to(
        MACOS_RUNTIME_APP_NAME
    )
    names = {
        *(prefix + relative for relative in macos_package.MACOS_RUNTIME_REQUIRED_ENTRIES),
        prefix + identity_relative.as_posix(),
        *(
            prefix + Path("Contents", "Resources", RUNTIME_LICENSE_DIR_NAME, filename).as_posix()
            for filename in legal_names
        ),
    }
    with zipfile.ZipFile(zip_path, "w") as archive:
        if release is not None:
            archive.writestr(
                prefix + runtime_release_relative_path("macos").as_posix(),
                json.dumps({"schema_version": 1, "version": release}),
            )
        for name in sorted(names):
            if name == missing_member:
                continue
            payload = b"" if empty_legal is not None and name == empty_legal else b"payload"
            archive.writestr(name, payload)
        for name in extra_members:
            archive.writestr(name, b"metadata")


def test_macos_runtime_zip_structure_rejects_appledouble_and_incomplete_legal_files(tmp_path: Path) -> None:
    prefix = f"{MACOS_RUNTIME_APP_NAME}/"
    legal_name = prefix + Path("Contents", "Resources", RUNTIME_LICENSE_DIR_NAME, RUNTIME_LEGAL_FILENAMES[0]).as_posix()
    valid = tmp_path / "valid.zip"
    appledouble = tmp_path / "appledouble.zip"
    macosx = tmp_path / "macosx.zip"
    finder_metadata = tmp_path / "finder-metadata.zip"
    wrong_root = tmp_path / "wrong-root.zip"
    missing_legal = tmp_path / "missing-legal.zip"
    empty_legal = tmp_path / "empty-legal.zip"

    _write_structural_zip(valid)
    _write_structural_zip(appledouble, extra_members=(f"{prefix}Contents/Resources/._LICENSE.txt",))
    _write_structural_zip(macosx, extra_members=(f"{prefix}__MACOSX/metadata",))
    _write_structural_zip(finder_metadata, extra_members=(f"{prefix}Contents/Resources/.DS_Store",))
    _write_structural_zip(missing_legal, missing_member=legal_name)
    _write_structural_zip(empty_legal, empty_legal=legal_name)
    with zipfile.ZipFile(wrong_root, "w") as archive:
        archive.writestr("Other.app/file", b"payload")

    package_runtime.validate_macos_runtime_zip_structure(valid)
    for path in (appledouble, macosx, finder_metadata):
        with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="archive metadata"):
            package_runtime.validate_macos_runtime_zip_structure(path)
    with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="top-level root"):
        package_runtime.validate_macos_runtime_zip_structure(wrong_root)
    with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="required file"):
        package_runtime.validate_macos_runtime_zip_structure(missing_legal)
    with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="empty legal file"):
        package_runtime.validate_macos_runtime_zip_structure(empty_legal)


@pytest.mark.parametrize(("release", "godwinmix"), [("0.2.24", False), ("0.2.25", True)])
def test_macos_zip_requires_its_own_notices_and_source_archives(tmp_path: Path, release: str, godwinmix: bool) -> None:
    materials = tuple(name for name, _ in archive_records("macos", godwinmix=godwinmix))
    if godwinmix:
        materials += GODWINMIX_NOTICES
    legal_names = (PROJECT_APACHE_FILENAME, *COMMON_LEGAL_FILENAMES, *materials)
    archive = tmp_path / "runtime.zip"
    _write_structural_zip(archive, release=release, legal_names=legal_names)
    package_runtime.validate_macos_runtime_zip_structure(archive)
    for name in materials:
        member = f"{MACOS_RUNTIME_APP_NAME}/Contents/Resources/licenses/{name}"
        _write_structural_zip(archive, release=release, legal_names=legal_names, missing_member=member)
        with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="missing a required file"):
            package_runtime.validate_macos_runtime_zip_structure(archive)
        _write_structural_zip(archive, release=release, legal_names=legal_names, empty_legal=member)
        with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="empty legal file"):
            package_runtime.validate_macos_runtime_zip_structure(archive)


def test_macos_runtime_zip_creation_always_disables_resource_forks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[tuple[str, ...]] = []

    def fake_run(command: tuple[str, ...], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(command)
        Path(command[-1]).write_bytes(b"zip")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    def fake_which(name: str) -> str | None:
        return "/usr/bin/ditto" if name == "ditto" else None

    monkeypatch.setattr(package_runtime.shutil, "which", fake_which)
    monkeypatch.setattr(package_runtime.subprocess, "run", fake_run)
    app = tmp_path / MACOS_RUNTIME_APP_NAME
    app.mkdir()
    zip_path = tmp_path / "runtime.zip"

    package_runtime._create_zip_with_ditto(app, zip_path)

    assert calls == [
        ("/usr/bin/ditto", "-c", "-k", "--norsrc", "--keepParent", str(app), str(zip_path)),
    ]


def test_macos_runtime_zip_is_reextracted_through_product_pipeline(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    app = tmp_path / "source" / MACOS_RUNTIME_APP_NAME
    _write_macos_app(app)
    license_dir = app / "Contents" / "Resources" / RUNTIME_LICENSE_DIR_NAME
    license_dir.mkdir(parents=True)
    for filename in RUNTIME_LEGAL_FILENAMES:
        (license_dir / filename).write_text(filename, encoding="utf-8")
    zip_path = tmp_path / "runtime.zip"
    _zip_tree(app, MACOS_RUNTIME_APP_NAME, zip_path)
    source_identity = macos_package.load_macos_runtime_identity(macos_package.macos_runtime_identity_path(app))
    verified_apps: list[Path] = []
    monkeypatch.setattr(package_runtime, "_verify_codesign", verified_apps.append)

    zip_sha256, unpacked_size = package_runtime._validate_built_zip(
        zip_path,
        source_identity=source_identity,
        verification_root=tmp_path / "verification",
    )

    assert zip_sha256 == hashlib.sha256(zip_path.read_bytes()).hexdigest()
    assert unpacked_size > 0
    assert len(verified_apps) == 1
    assert verified_apps[0].name == MACOS_RUNTIME_APP_NAME
    assert verified_apps[0] != app
    assert all(
        (verified_apps[0] / "Contents" / "Resources" / RUNTIME_LICENSE_DIR_NAME / name).is_file()
        for name in RUNTIME_LEGAL_FILENAMES
    )


def test_macos_runtime_zip_is_published_only_after_validation(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(package_runtime.sys, "platform", "darwin")
    app = tmp_path / MACOS_RUNTIME_APP_NAME
    app.mkdir()
    output = tmp_path / "output" / "runtime.zip"
    identity = cast(
        macos_package.MacOSRuntimeIdentity,
        SimpleNamespace(
            nexus_web_ui_version="0.1.0",
            web_protocol=CURRENT_WEB_PROTOCOL,
            bridge_abi=5,
            built_from_commit="abc123def456",
            runtime_version="local-release",
        ),
    )

    def fake_validate_source(_app: Path) -> macos_package.MacOSRuntimeIdentity:
        return identity

    monkeypatch.setattr(package_runtime, "_validate_source_app", fake_validate_source)

    def current_release(_root: Path, _platform: str) -> str:
        return package_runtime.MACOS_RUNTIME_RELEASE_VERSION

    monkeypatch.setattr(package_runtime, "read_runtime_release", current_release)

    def fake_create(_app: Path, path: Path) -> None:
        path.write_bytes(b"verified zip")

    monkeypatch.setattr(package_runtime, "_create_zip_with_ditto", fake_create)

    def fake_validate_zip(
        _path: Path,
        *,
        source_identity: macos_package.MacOSRuntimeIdentity,
        verification_root: Path,
    ) -> tuple[str, int]:
        del source_identity, verification_root
        return hashlib.sha256(b"verified zip").hexdigest(), 1234

    monkeypatch.setattr(package_runtime, "_validate_built_zip", fake_validate_zip)

    result = package_runtime.build_macos_runtime_package(app=app, output_path=output)

    assert result.zip_path == output
    assert result.source_identity == "abc123def456"
    assert result.runtime_version == package_runtime.MACOS_RUNTIME_RELEASE_VERSION
    assert f"-{result.runtime_version}-" in package_runtime._default_zip_name(identity)
    assert output.read_bytes() == b"verified zip"
    assert not list(output.parent.glob(".nexus-runtime-package-*"))

    with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="already exists"):
        package_runtime.build_macos_runtime_package(app=app, output_path=output)
    assert output.read_bytes() == b"verified zip"
    assert not list(output.parent.glob(".nexus-runtime-package-*"))

    failed_output = tmp_path / "output" / "failed.zip"

    def fail_validation(*_args: object, **_kwargs: object) -> tuple[str, int]:
        raise package_runtime.MacOSRuntimePackagingError("invalid package")

    monkeypatch.setattr(package_runtime, "_validate_built_zip", fail_validation)
    with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="invalid package"):
        package_runtime.build_macos_runtime_package(app=app, output_path=failed_output)
    assert not failed_output.exists()
    assert not list(output.parent.glob(".nexus-runtime-package-*"))


@pytest.mark.usefixtures("runtime_source_archives")
def test_macos_runtime_concurrent_packages_cannot_overwrite_delivery(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # Only bypass the packager's host guard; extraction must use the real OS.
    monkeypatch.setattr(package_runtime, "sys", SimpleNamespace(platform="darwin"))
    apps = tuple(tmp_path / name / MACOS_RUNTIME_APP_NAME for name in ("first", "second"))
    cef = tmp_path / "cef"
    cef.mkdir()
    (cef / "LICENSE.txt").write_text("CEF license")
    (cef / "CREDITS.html").write_text("Chromium credits")
    for index, app in enumerate(apps):
        _write_macos_app(app)
        build_helper.install_macos_runtime_legal_files(cef_root=cef, app=app)
        release = write_runtime_release(app, "macos")
        relative = release.relative_to(app).as_posix()
        identity_path = macos_package.macos_runtime_identity_path(app)
        payload = json.loads(identity_path.read_text())
        payload["file_sha256"][relative] = hashlib.sha256(release.read_bytes()).hexdigest()
        payload["required_entries"].append(relative)
        identity_path.write_text(json.dumps(payload))
        (app / "Contents" / "Resources" / "marker").write_text(str(index), encoding="utf-8")

    def source_identity(app: Path) -> macos_package.MacOSRuntimeIdentity:
        return macos_package.load_macos_runtime_identity(macos_package.macos_runtime_identity_path(app))

    def skip_codesign(_app: Path) -> None:
        pass

    barrier = Barrier(2)

    def create_zip(app: Path, path: Path) -> None:
        _zip_tree(app, MACOS_RUNTIME_APP_NAME, path)
        # Both calls must pass the initial existence check before either publishes.
        barrier.wait(timeout=10)

    monkeypatch.setattr(package_runtime, "_validate_source_app", source_identity)
    monkeypatch.setattr(package_runtime, "_verify_codesign", skip_codesign)
    monkeypatch.setattr(package_runtime, "_create_zip_with_ditto", create_zip)
    output = tmp_path / "output" / "runtime.zip"
    successes: list[package_runtime.MacOSRuntimePackageResult] = []
    failures: list[package_runtime.MacOSRuntimePackagingError] = []
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(package_runtime.build_macos_runtime_package, app=app, output_path=output) for app in apps
        ]
        for future in futures:
            try:
                successes.append(future.result(timeout=30))
            except package_runtime.MacOSRuntimePackagingError as exc:
                failures.append(exc)

    assert len(successes) == len(failures) == 1
    assert "already exists" in str(failures[0])
    assert successes[0].zip_sha256 == hashlib.sha256(output.read_bytes()).hexdigest()
    package_runtime.validate_macos_runtime_zip_structure(output)
    assert list(output.parent.iterdir()) == [output]


def test_macos_runtime_source_rejects_metadata_and_non_release_identity(tmp_path: Path) -> None:
    app = tmp_path / MACOS_RUNTIME_APP_NAME
    forbidden = app / "Contents" / "Resources" / "._runtime.json"
    forbidden.parent.mkdir(parents=True)
    forbidden.write_bytes(b"metadata")

    with pytest.raises(package_runtime.MacOSRuntimePackagingError, match="metadata payload"):
        package_runtime._assert_source_tree_has_no_metadata_payload(app)

    clean_identity = cast(
        macos_package.MacOSRuntimeIdentity,
        SimpleNamespace(built_from_commit="a" * 40 + "+sha256:" + "b" * 64, build_kind="release"),
    )
    package_runtime._assert_publishable_source_identity(clean_identity)
    for identity in (
        SimpleNamespace(built_from_commit="abc123def456+dirty", build_kind="release"),
        SimpleNamespace(built_from_commit="a" * 40 + "+sha256:" + "b" * 64, build_kind="debug"),
    ):
        with pytest.raises(package_runtime.MacOSRuntimePackagingError):
            package_runtime._assert_publishable_source_identity(cast(macos_package.MacOSRuntimeIdentity, identity))


@pytest.mark.parametrize("platform", ("macos", "windows"))
def test_component_release_metadata_keeps_platform_versions_independent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str
) -> None:
    from nexus_web.runtime.availability.package import metadata

    windows_version = metadata.RUNTIME_RELEASE_VERSION
    monkeypatch.setattr(metadata, "MACOS_RUNTIME_RELEASE_VERSION", "0.3.0")
    metadata.write_runtime_release(tmp_path, platform)
    assert metadata.read_runtime_release(tmp_path, platform) == ("0.3.0" if platform == "macos" else windows_version)


def test_component_version_is_integrity_checked(tmp_path: Path) -> None:
    import json

    from nexus_web.runtime.availability.package.metadata import (
        MACOS_RUNTIME_RELEASE_VERSION,
        read_runtime_release,
        write_runtime_release,
    )

    app = tmp_path / MACOS_RUNTIME_APP_NAME
    _write_macos_app(app)
    release_path = write_runtime_release(app, "macos")
    identity_path = macos_package.macos_runtime_identity_path(app)
    identity = macos_package.load_macos_runtime_identity(identity_path)
    with pytest.raises(macos_package.MacOSRuntimeIdentityError, match="integrity"):
        macos_package.validate_macos_runtime_package(app, identity, verify_hashes=True)
    payload = json.loads(identity_path.read_text())
    relative = release_path.relative_to(app).as_posix()
    payload["file_sha256"][relative] = hashlib.sha256(release_path.read_bytes()).hexdigest()
    identity_path.write_text(json.dumps(payload))
    identity = macos_package.load_macos_runtime_identity(identity_path)
    macos_package.validate_macos_runtime_package(app, identity, verify_hashes=True)
    assert read_runtime_release(app, "macos") == MACOS_RUNTIME_RELEASE_VERSION
    release_path.write_text('{"schema_version": 1, "version": "0.0.0"}')
    with pytest.raises(macos_package.MacOSRuntimeIdentityError, match="hash mismatch"):
        macos_package.validate_macos_runtime_package(app, identity, verify_hashes=True)
