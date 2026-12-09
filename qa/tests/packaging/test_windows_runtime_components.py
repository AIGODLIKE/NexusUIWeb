from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from nexus_web.build_scripts._shared.runtime_licenses import (
    PROJECT_APACHE_FILENAME,
    PROJECT_GPL_FILENAME,
    PROJECT_NOTICE_FILENAME,
)
from nexus_web.build_scripts.windows.runtime_components import (
    WINDOWS_RUNTIME_COMPONENT_PATHS,
    WindowsRuntimeComponentError,
    validate_windows_runtime_components,
    validate_windows_runtime_legal_sources,
)
from nexus_web.cef.version_config import WINDOWS_CEF_PLATFORM_KEY, load_cef_build_config
from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.metadata import RUNTIME_RELEASE_FILENAME
from qa.tests._paths import REPO_ROOT
from qa.tests.packaging.test_windows_runtime_package import (
    _LEGACY_LEGAL_FILES,
    _REPOSITORY_LEGAL_FILES,
    _write_runtime_zip,
)


@pytest.mark.parametrize(
    ("release", "notice"), [("0.2.11", PROJECT_NOTICE_FILENAME), ("0.2.12", "WINDOWS_PROJECT_NOTICE.txt")]
)
def test_gpl_only_package_uses_its_versioned_sources(tmp_path: Path, release: str, notice: str) -> None:
    repo = tmp_path / "source"
    legal = tmp_path / "runtime/licenses"
    legal.mkdir(parents=True)
    (legal.parent / RUNTIME_RELEASE_FILENAME).write_text(json.dumps({"schema_version": 1, "version": release}))
    for path, name in (*_LEGACY_LEGAL_FILES, ("COPYING", PROJECT_GPL_FILENAME)):
        if name == PROJECT_APACHE_FILENAME:
            continue
        content = (REPO_ROOT / path).read_bytes()
        source = repo / path
        if name == PROJECT_GPL_FILENAME:
            source = repo / "nexus_web/LICENSE"
        if name == PROJECT_NOTICE_FILENAME:
            source = source.with_name(notice)
            content = release.encode()
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_bytes(content)
        (legal / name).write_bytes(content)
    for name in ("LICENSE.txt", "CREDITS.html"):
        (legal / name).write_bytes(b"upstream")
    validate_windows_runtime_legal_sources(legal, repo_root=repo)
    (legal / PROJECT_NOTICE_FILENAME).write_bytes(b"another release")
    with pytest.raises(WindowsRuntimeComponentError, match=PROJECT_NOTICE_FILENAME):
        validate_windows_runtime_legal_sources(legal, repo_root=repo)


def test_historical_windows_notice_cannot_be_replaced_by_current_notice(tmp_path: Path) -> None:
    legal = tmp_path / "licenses"
    legal.mkdir()
    (tmp_path / RUNTIME_RELEASE_FILENAME).write_text(json.dumps({"schema_version": 1, "version": "0.2.14"}))
    current = REPO_ROOT / "nexus_web/cef/packaging/licenses/WINDOWS_PROJECT_NOTICE.txt"
    (legal / PROJECT_NOTICE_FILENAME).write_bytes(current.read_bytes())
    with pytest.raises(WindowsRuntimeComponentError, match=PROJECT_NOTICE_FILENAME):
        validate_windows_runtime_legal_sources(legal, repo_root=REPO_ROOT)


def _write_component_fixture(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    cef_root = tmp_path / "cef"
    package_root = tmp_path / "runtime"
    license_dir = package_root / "licenses"
    manifest_path = tmp_path / "runtime_components.json"
    license_dir.mkdir(parents=True)
    (license_dir / "NOTICE.txt").write_text("notice", encoding="utf-8")

    components: list[dict[str, object]] = []
    for index, package_path in enumerate(WINDOWS_RUNTIME_COMPONENT_PATHS):
        source_path = Path("Release", package_path)
        content = f"component-{index}".encode()
        source_file = cef_root / source_path
        package_file = package_root / package_path
        source_file.parent.mkdir(parents=True, exist_ok=True)
        package_file.parent.mkdir(parents=True, exist_ok=True)
        source_file.write_bytes(content)
        package_file.write_bytes(content)
        components.append(
            {
                "authenticode": "test-status",
                "license_coverage": ["NOTICE.txt"],
                "package_path": package_path,
                "sha256": sha256_file(source_file),
                "size": len(content),
                "source_path": source_path.as_posix(),
                "version": "test-version",
            }
        )

    config = load_cef_build_config(WINDOWS_CEF_PLATFORM_KEY)
    manifest_path.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "cef_distribution": {
                    "cef_version": config.cef_version,
                    "download_url": config.download_url,
                    "sha256": config.sha256,
                },
                "components": components,
            }
        ),
        encoding="utf-8",
    )
    return cef_root, package_root, license_dir, manifest_path


def test_windows_runtime_components_verify_source_package_and_notice_coverage(tmp_path: Path) -> None:
    cef_root, package_root, license_dir, manifest_path = _write_component_fixture(tmp_path)

    validate_windows_runtime_components(
        cef_root=cef_root,
        package_root=package_root,
        license_dir=license_dir,
        manifest_path=manifest_path,
    )

    target = package_root / WINDOWS_RUNTIME_COMPONENT_PATHS[0]
    target.write_bytes(b"x" * target.stat().st_size)
    with pytest.raises(WindowsRuntimeComponentError, match="runtime package SHA-256 mismatch"):
        validate_windows_runtime_components(
            cef_root=cef_root,
            package_root=package_root,
            license_dir=license_dir,
            manifest_path=manifest_path,
        )


def test_windows_runtime_components_reject_missing_notice_coverage(tmp_path: Path) -> None:
    cef_root, package_root, license_dir, manifest_path = _write_component_fixture(tmp_path)
    (license_dir / "NOTICE.txt").unlink()

    with pytest.raises(WindowsRuntimeComponentError, match="Missing notice coverage"):
        validate_windows_runtime_components(
            cef_root=cef_root,
            package_root=package_root,
            license_dir=license_dir,
            manifest_path=manifest_path,
        )


def test_windows_runtime_rejects_dll_left_by_previous_sdk(tmp_path: Path) -> None:
    cef_root, package_root, license_dir, manifest_path = _write_component_fixture(tmp_path)
    (package_root / "libEGL.dll").write_bytes(b"previous SDK")
    with pytest.raises(WindowsRuntimeComponentError, match="Unlisted Windows runtime DLL.*libEGL"):
        validate_windows_runtime_components(
            cef_root=cef_root, package_root=package_root, license_dir=license_dir, manifest_path=manifest_path
        )


@pytest.mark.usefixtures("runtime_source_archives")
def test_new_runtime_rejects_source_archive_left_by_previous_sdk(tmp_path: Path) -> None:
    from qa.tests.packaging.test_windows_runtime_package import _write_repository_legal_files

    legal = tmp_path / "licenses"
    _write_repository_legal_files(legal)
    for name in ("LICENSE.txt", "CREDITS.html"):
        (legal / name).write_bytes(b"upstream")
    (tmp_path / RUNTIME_RELEASE_FILENAME).write_text(json.dumps({"schema_version": 1, "version": "0.2.23"}))
    (legal / "ffmpeg.tar.gz").write_bytes(b"previous SDK")
    with pytest.raises(WindowsRuntimeComponentError, match="CEF 150 source archive"):
        validate_windows_runtime_legal_sources(legal, repo_root=REPO_ROOT)


@pytest.mark.usefixtures("runtime_source_archives")
@pytest.mark.parametrize("filename", [filename for _source, filename in _REPOSITORY_LEGAL_FILES])
@pytest.mark.parametrize("boundary", ("zip", "delivery"))
def test_maintainer_reuse_rejects_stale_repository_materials(tmp_path: Path, filename: str, boundary: str) -> None:
    from nexus_web.build_scripts.delivery import build_package
    from nexus_web.build_scripts.windows.runtime_zip import WindowsRuntimePackagingError, validate_windows_runtime_zip
    from nexus_web.identity.runtime import WINDOWS_RUNTIME_DIR_NAME
    from nexus_web.runtime.availability.package.windows import (
        load_windows_runtime_identity,
        runtime_identity_path,
        validate_windows_runtime_package_deep,
    )

    archive = tmp_path / "original.zip"
    _write_runtime_zip(archive, legal_overrides={filename: b"previous material"})
    original = archive.read_bytes()
    with zipfile.ZipFile(archive) as package:
        package.extractall(tmp_path / "unpacked")
    runtime = tmp_path / "unpacked" / WINDOWS_RUNTIME_DIR_NAME
    # User-side integrity validation continues to accept the unchanged old package.
    validate_windows_runtime_package_deep(runtime, load_windows_runtime_identity(runtime_identity_path(runtime)))
    if boundary == "zip":
        with pytest.raises(WindowsRuntimePackagingError, match="repackage the runtime: " + filename):
            validate_windows_runtime_zip(archive)
    else:
        with pytest.raises(build_package.PackageBuildError, match="repackage the runtime: " + filename):
            build_package.build_windows_distribution_package(output_root=tmp_path / "out", runtime_package_root=runtime)
        assert not (tmp_path / "out").exists()
    assert archive.read_bytes() == original


@pytest.mark.usefixtures("runtime_source_archives", "windows_component_manifest")
@pytest.mark.parametrize("boundary", ("zip", "delivery"))
def test_maintainer_reuse_checks_components_against_pinned_sdk(tmp_path: Path, boundary: str) -> None:
    from nexus_web.build_scripts.delivery import build_package
    from nexus_web.build_scripts.windows.runtime_zip import WindowsRuntimePackagingError, validate_windows_runtime_zip
    from nexus_web.identity.runtime import WINDOWS_RUNTIME_DIR_NAME

    archive = tmp_path / "runtime.zip"
    _write_runtime_zip(archive, component_overrides={"dxil.dll": b"old-data"})
    if boundary == "zip":
        with pytest.raises(WindowsRuntimePackagingError, match="SHA-256 mismatch for dxil.dll"):
            validate_windows_runtime_zip(archive)
    else:
        with zipfile.ZipFile(archive) as package:
            package.extractall(tmp_path)
        with pytest.raises(build_package.PackageBuildError, match="SHA-256 mismatch for dxil.dll"):
            build_package.build_windows_distribution_package(
                output_root=tmp_path / "out", runtime_package_root=tmp_path / WINDOWS_RUNTIME_DIR_NAME
            )
