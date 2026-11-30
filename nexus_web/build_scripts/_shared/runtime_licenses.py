"""Copy and validate legal files required by distributable runtime packages."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Final, Literal

from nexus_web.runtime.availability.package.file_operations import sha256_file
from nexus_web.runtime.availability.package.metadata import read_runtime_release, release_version_key

RUNTIME_LICENSE_DIR_NAME: Final = "licenses"
PROJECT_APACHE_FILENAME: Final = "NEXUS_UI_WEB_APACHE-2.0.txt"
PROJECT_GPL_FILENAME: Final = "NEXUS_UI_WEB_GPL-3.0.txt"
PROJECT_NOTICE_FILENAME: Final = "NEXUS_UI_WEB_NOTICE.txt"
CEF_LICENSE_FILENAME: Final = "LICENSE.txt"
CHROMIUM_CREDITS_FILENAME: Final = "CREDITS.html"
COMMON_LEGAL_FILENAMES: Final = (
    PROJECT_NOTICE_FILENAME,
    CEF_LICENSE_FILENAME,
    CHROMIUM_CREDITS_FILENAME,
)

RUNTIME_LEGAL_FILENAMES: Final = (PROJECT_GPL_FILENAME, *COMMON_LEGAL_FILENAMES)
_BOTH_PROJECT_LICENSES: Final = (PROJECT_GPL_FILENAME, PROJECT_APACHE_FILENAME)

_FIRST_APACHE_RELEASE: Final = {"macos": (0, 2, 14), "windows": (0, 2, 13)}


# Exact upstream inputs are cached beside the two unpacked SDKs.
_FFMPEG_ARCHIVE: Final = (
    "ffmpeg-ad41607c61898cf7150e0fb20fe4bbabd44922a3.tar.gz",
    "beea2875217ae5170ee245caffd09d4360fe4ead07b3002c0a51e40fba3855e9",
)
_CEF_ARCHIVES: Final = {
    "macos": (
        "cef-a61e9a5c7b50330dbf35c559c37be9927a8ae5b3.tar.gz",
        "1fc7bf96dab319f09e8fc3b3193ea6871e4de8a1ed517e8704e13f81ad69a92a",
    ),
    "windows": (
        "cef-c1a097eaa7738483abe2ea9d6297a937d6a884c0.tar.gz",
        "7472e96eef44ee68e13af65601504c0b60adc8be867e1b135d81b1191802d15f",
    ),
}


class RuntimeLicensePackagingError(RuntimeError):
    """Raised when a runtime legal file is unavailable or empty."""


def third_party_archives(directory: Path, platform: str) -> tuple[Path, ...]:
    files: list[Path] = []
    for name, expected in (_CEF_ARCHIVES[platform], _FFMPEG_ARCHIVE):
        archive = directory / name
        if archive.is_symlink() or not archive.is_file() or sha256_file(archive) != expected:
            raise RuntimeLicensePackagingError(f"Missing or incorrect third-party archive: {archive}")
        files.append(archive)
    return tuple(files)


def project_legal_sources(
    repo_root: Path, licenses: tuple[str, ...] = _BOTH_PROJECT_LICENSES
) -> tuple[tuple[Path, str], ...]:
    sources = (
        (repo_root / "COPYING", PROJECT_GPL_FILENAME),
        (repo_root / "nexus_web" / "LICENSE", PROJECT_APACHE_FILENAME),
    )
    return tuple((path, name) for path, name in sources if name in licenses)


def runtime_uses_apache_license(package_root: Path, platform: Literal["macos", "windows"]) -> bool:
    release = read_runtime_release(package_root, platform)
    return release is not None and release_version_key(release) >= _FIRST_APACHE_RELEASE[platform]


def install_runtime_legal_files(
    *,
    repo_root: Path,
    project_notice: Path,
    cef_root: Path,
    license_dir: Path,
) -> None:
    """Copy all legal files required by a distributable runtime package."""

    if not project_notice.is_file():
        raise RuntimeLicensePackagingError(f"Runtime project notice is missing: {project_notice}")
    apache_only = "SPDX-License-Identifier: Apache-2.0" in project_notice.read_text(encoding="utf-8").splitlines()
    licenses = (PROJECT_APACHE_FILENAME,) if apache_only else _BOTH_PROJECT_LICENSES
    sources = (
        *project_legal_sources(repo_root, licenses),
        (project_notice, PROJECT_NOTICE_FILENAME),
        (cef_root / "LICENSE.txt", CEF_LICENSE_FILENAME),
        (cef_root / "CREDITS.html", CHROMIUM_CREDITS_FILENAME),
    )
    platform = "windows" if project_notice.name == "WINDOWS_PROJECT_NOTICE.txt" else "macos"
    for archive in third_party_archives(repo_root / "CEF" / "upstream", platform):
        sources += ((archive, archive.name),)
    for source, _destination_name in sources:
        if not source.is_file() or source.stat().st_size == 0:
            raise RuntimeLicensePackagingError(f"Runtime legal source is missing or empty: {source}")

    license_dir.mkdir(parents=True, exist_ok=True)
    old_gpl = license_dir / PROJECT_GPL_FILENAME
    if apache_only and (old_gpl.exists() or old_gpl.is_symlink()):
        if (
            old_gpl.is_symlink()
            or not old_gpl.is_file()
            or old_gpl.read_bytes() != (repo_root / "COPYING").read_bytes()
        ):
            raise RuntimeLicensePackagingError(f"Unexpected existing project license: {old_gpl}")
        old_gpl.unlink()
    for source, destination_name in sources:
        shutil.copy2(source, license_dir / destination_name)
    validate_runtime_legal_files(
        license_dir, apache_repo_root=repo_root, project_licenses=licenses, project_notice=project_notice
    )


def validate_runtime_legal_files(
    license_dir: Path,
    *,
    cef_root: Path | None = None,
    apache_repo_root: Path | None = None,
    project_licenses: tuple[str, ...] | None = None,
    project_notice: Path | None = None,
) -> None:
    """Validate legacy legal files and compare any explicitly selected legal sources."""

    if project_licenses is None:
        project_licenses = (PROJECT_GPL_FILENAME,) if apache_repo_root is None else _BOTH_PROJECT_LICENSES
    old_gpl = license_dir / PROJECT_GPL_FILENAME
    if PROJECT_GPL_FILENAME not in project_licenses and (old_gpl.exists() or old_gpl.is_symlink()):
        raise RuntimeLicensePackagingError(f"Unexpected project GPL license in Apache-only runtime: {old_gpl}")
    for filename in (*project_licenses, *COMMON_LEGAL_FILENAMES):
        path = license_dir / filename
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeLicensePackagingError(f"Runtime package legal file is missing or empty: {path}")

    sources = () if apache_repo_root is None else project_legal_sources(apache_repo_root, project_licenses)
    if project_notice is not None:
        sources += ((project_notice, PROJECT_NOTICE_FILENAME),)
    if cef_root is not None:
        sources += tuple((cef_root / name, name) for name in (CEF_LICENSE_FILENAME, CHROMIUM_CREDITS_FILENAME))
    for source, filename in sources:
        _compare_legal_file(source, license_dir / filename)


def _compare_legal_file(source: Path, packaged: Path) -> None:
    try:
        source_content = source.read_bytes()
        package_content = packaged.read_bytes()
    except OSError as exc:
        raise RuntimeLicensePackagingError(
            f"Cannot compare runtime legal file {packaged.name} with {source}: {exc}"
        ) from exc
    if not source_content:
        raise RuntimeLicensePackagingError(f"Runtime legal source is empty: {source}")
    if package_content != source_content:
        raise RuntimeLicensePackagingError(
            f"Runtime legal file differs from its source; repackage the runtime: {packaged.name}"
        )


__all__ = [
    "CEF_LICENSE_FILENAME",
    "COMMON_LEGAL_FILENAMES",
    "CHROMIUM_CREDITS_FILENAME",
    "PROJECT_APACHE_FILENAME",
    "PROJECT_GPL_FILENAME",
    "PROJECT_NOTICE_FILENAME",
    "RUNTIME_LEGAL_FILENAMES",
    "RUNTIME_LICENSE_DIR_NAME",
    "RuntimeLicensePackagingError",
    "install_runtime_legal_files",
    "project_legal_sources",
    "runtime_uses_apache_license",
    "third_party_archives",
    "validate_runtime_legal_files",
]
