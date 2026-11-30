from __future__ import annotations

import errno
import hashlib
import http.server
import json
import os
import stat
import struct
import subprocess
import sys
import threading
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web.runtime.availability.package import install as public_install
from nexus_web.runtime.availability.package import macos as macos_package
from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package import windows as windows_package
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime_downloader import model, worker
from nexus_web.runtime_downloader.model import JobSource
from nexus_web.runtime_downloader.package import (
    PackageArtifactInput,
    PackageError,
    PackageHooks,
    PreparedRuntimePackage,
    assert_online_transfer_space,
    prepare_runtime_package,
    read_prepared_package,
    write_prepared_package,
)
from nexus_web.runtime_downloader.transfer import RemoteArtifact
from qa.tests.runtime._runtime_fixtures import (
    _MACOS_TOP_ROOT,
    _WINDOWS_TOP_ROOT,
    _artifact_for,
    _macos_zip,
    _windows_zip,
    _write_job,
    _write_macos_app,
    _zip_tree,
)
from qa.tests.runtime._runtime_fixtures import (
    _isolated_public_runtime_layout as _macos_layout,
)


def _identity(platform: str = "macos", arch: str = "arm64") -> model.RuntimeCompatibilityIdentity:
    if platform == "macos":
        macos_expected = macos_package.expected_macos_runtime_identity()
        return model.RuntimeCompatibilityIdentity(
            platform=platform,
            arch=arch,
            cef_version=macos_expected.cef_version,
            chromium_version=macos_expected.chromium_version,
            web_protocol=macos_expected.web_protocol,
            bridge_abi=macos_expected.bridge_abi,
        )
    windows_expected = windows_package.expected_windows_runtime_identity()
    return model.RuntimeCompatibilityIdentity(
        platform=platform,
        arch=arch,
        cef_version=windows_expected.cef_version,
        chromium_version=windows_expected.chromium_version,
        web_protocol=windows_expected.web_protocol,
        bridge_abi=windows_expected.bridge_abi,
    )


def _hooks() -> PackageHooks:
    return PackageHooks(check_control=lambda stage: None, report_stage=lambda stage: None)


@pytest.mark.skipif(os.name != "nt", reason="Windows extended-length installation paths")
def test_windows_long_source_and_legacy_prepared_path_resume(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from nexus_web.runtime.availability.package.file_operations import filesystem_path
    from nexus_web.runtime_downloader.prepared_package import validate_prepared_runtime_package

    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path / "home")
    layout = public_install.public_runtime_layout("windows", "x64")
    original = _windows_zip(tmp_path)
    source = tmp_path / ("来源" * 45) / ("安装" * 45) / "runtime.zip"
    addressed = filesystem_path(source)
    addressed.parent.mkdir(parents=True)
    addressed.write_bytes(original.read_bytes())
    assert len(str(source)) > 260
    prepared = _prepare(layout, source)
    record = tmp_path / "prepared.json"
    write_prepared_package(record, prepared)
    payload = json.loads(record.read_text())
    payload["staging_path"] = str(prepared.staging_path).removeprefix("\\\\?\\")
    record.write_text(json.dumps(payload))
    resumed = validate_prepared_runtime_package(
        read_prepared_package(record),
        source=JobSource.LOCAL,
        layout=layout,
        job_id="0123456789abcdef",
        identity=_identity("windows", "x64"),
        hooks=_hooks(),
    )
    assert resumed.staging_path.samefile(prepared.staging_path)
    assert resumed.zip_sha256 == hashlib.sha256(original.read_bytes()).hexdigest()


def _prepare(
    layout: public_runtime.PublicRuntimePackageLayout,
    zip_path: Path,
    *,
    source: JobSource = JobSource.LOCAL,
    artifact: RemoteArtifact | None = None,
    job_id: str = "0123456789abcdef",
) -> PreparedRuntimePackage:
    return prepare_runtime_package(
        zip_path=zip_path,
        source=source,
        layout=layout,
        job_id=job_id,
        identity=_identity(layout.platform_name, layout.arch),
        artifact=PackageArtifactInput(
            online_artifact=artifact,
            zip_sha256=artifact.sha256 if artifact is not None else None,
            manifest_source_key="b" * 64 if artifact is not None else None,
        ),
        hooks=_hooks(),
    )


def test_prepare_local_mac_zip_produces_valid_prepared_tree(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)
    original_bytes = zip_path.read_bytes()
    original_mtime = zip_path.stat().st_mtime_ns

    prepared = _prepare(layout, zip_path)

    package_root = prepared.staging_path / _MACOS_TOP_ROOT
    assert package_root.joinpath(*macos_package.MACOS_RUNTIME_EXECUTABLE).is_file()
    assert os.access(package_root.joinpath(*macos_package.MACOS_RUNTIME_EXECUTABLE), os.X_OK)
    assert (package_root / "Contents" / "Frameworks" / "CEFLink").is_symlink()
    assert prepared.package_id.startswith("nexus-web-ui-runtime-macos-arm64-local-debug-")
    assert prepared.source_version == "local-debug"
    assert prepared.zip_sha256 == hashlib.sha256(original_bytes).hexdigest()
    assert zip_path.read_bytes() == original_bytes
    assert zip_path.stat().st_mtime_ns == original_mtime

    prepared_path = tmp_path / "prepared.json"
    write_prepared_package(prepared_path, prepared)
    restored = read_prepared_package(prepared_path)
    assert restored == prepared


def test_prepare_online_and_local_share_the_same_prepared_shape(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)
    artifact = _artifact_for(zip_path)

    online = _prepare(layout, zip_path, source=JobSource.ONLINE, artifact=artifact, job_id="aaaaaaaaaaaaaaaa")
    local = _prepare(layout, zip_path, job_id="bbbbbbbbbbbbbbbb")

    assert online.zip_sha256 == artifact.sha256
    assert local.zip_sha256 == artifact.sha256
    online_root = online.staging_path / _MACOS_TOP_ROOT
    local_root = local.staging_path / _MACOS_TOP_ROOT
    online_files = sorted(path.relative_to(online_root).as_posix() for path in online_root.rglob("*"))
    local_files = sorted(path.relative_to(local_root).as_posix() for path in local_root.rglob("*"))
    assert online_files == local_files
    assert online.identity == local.identity == _identity()


def test_prepared_schema_two_maps_legacy_online_revision_to_zero(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)
    online = _prepare(layout, zip_path, source=JobSource.ONLINE, artifact=_artifact_for(zip_path))
    path = tmp_path / "prepared.json"
    write_prepared_package(path, online)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["schema_version"] = 2
    del payload["runtime_revision"]
    path.write_text(json.dumps(payload), encoding="utf-8")

    restored = read_prepared_package(path)

    assert restored.runtime_revision == 0
    assert restored.artifact_id == online.artifact_id
    assert restored.zip_sha256 == online.zip_sha256


def test_prepare_accepts_older_source_version_when_compatible(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path, nexus_web_ui_version="0.0.1")

    prepared = _prepare(layout, zip_path)

    assert prepared.nexus_web_ui_version == "0.0.1"


def test_prepare_rejects_incompatible_and_wrong_platform_packages(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)

    wrong_protocol = _macos_zip(tmp_path, protocol=CURRENT_WEB_PROTOCOL + 99)
    with pytest.raises(PackageError) as excinfo:
        _prepare(layout, wrong_protocol)
    assert excinfo.value.code is model.ErrorCode.INVALID_PACKAGE

    windows_zip = _windows_zip(tmp_path)
    with pytest.raises(PackageError, match="top-level root"):
        _prepare(layout, windows_zip)

    windows_layout = public_install.public_runtime_layout("windows", "x64")
    prepared_windows = prepare_runtime_package(
        zip_path=windows_zip,
        source=JobSource.LOCAL,
        layout=windows_layout,
        job_id="cccccccccccccccc",
        identity=_identity("windows", "x64"),
        artifact=PackageArtifactInput(),
        hooks=_hooks(),
    )
    assert prepared_windows.staging_path.joinpath(_WINDOWS_TOP_ROOT).is_dir()
    assert prepared_windows.source_version == "0.1.0"

    macos_zip = _macos_zip(tmp_path)
    with pytest.raises(PackageError, match="top-level root"):
        prepare_runtime_package(
            zip_path=macos_zip,
            source=JobSource.LOCAL,
            layout=windows_layout,
            job_id="dddddddddddddddd",
            identity=_identity("windows", "x64"),
            artifact=PackageArtifactInput(),
            hooks=_hooks(),
        )

    from dataclasses import replace

    with pytest.raises(PackageError, match="requested runtime compatibility"):
        prepare_runtime_package(
            zip_path=macos_zip,
            source=JobSource.LOCAL,
            layout=layout,
            job_id="ffffffffffffffff",
            identity=replace(_identity(), cef_version="wrong-cef"),
            artifact=PackageArtifactInput(),
            hooks=_hooks(),
        )


def test_prepare_online_rejects_manifest_mismatches(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)
    artifact = _artifact_for(zip_path)

    from dataclasses import replace

    with pytest.raises(PackageError, match="nexus_web_ui_version"):
        _prepare(layout, zip_path, source=JobSource.ONLINE, artifact=replace(artifact, nexus_web_ui_version="9.9.9"))
    with pytest.raises(PackageError, match="unpacked size"):
        _prepare(
            layout,
            zip_path,
            source=JobSource.ONLINE,
            artifact=replace(artifact, unpacked_size_bytes=artifact.unpacked_size_bytes + 1),
        )


def _attack_zip(zip_path: Path, members: list[tuple[str, bytes]]) -> None:
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name, payload in members:
            archive.writestr(name, payload, compress_type=zipfile.ZIP_STORED)


def _expect_invalid(zip_path: Path, layout: public_runtime.PublicRuntimePackageLayout, match: str) -> None:
    with pytest.raises(PackageError, match=match) as excinfo:
        _prepare(layout, zip_path)
    assert excinfo.value.code is model.ErrorCode.INVALID_PACKAGE


@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_prepare_rejects_zip_path_attacks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    cases = (
        ([(f"{_MACOS_TOP_ROOT}/../evil", b"x")], "segments"),
        ([("../evil", b"x")], "segments"),
        ([("evil\\..\\x", b"x")], "illegal|segments"),
        ([(f"{_MACOS_TOP_ROOT}//x", b"x")], "segments"),
        ([(f"{_MACOS_TOP_ROOT}/./x", b"x")], "segments"),
        ([(f"/{_MACOS_TOP_ROOT}/x", b"x")], "absolute"),
        ([("C:/evil", b"x")], "drive"),
        ([(f"Other.app/{_MACOS_TOP_ROOT}", b"x")], "top-level root"),
        ([(f"{_MACOS_TOP_ROOT}/a", b"1"), (f"{_MACOS_TOP_ROOT}/a", b"2")], "duplicate"),
        ([(f"{_MACOS_TOP_ROOT}/A.txt", b"1"), (f"{_MACOS_TOP_ROOT}/a.TXT", b"2")], "conflicting"),
        ([(f"{_MACOS_TOP_ROOT}/a", b"1"), (f"{_MACOS_TOP_ROOT}/a/b", b"2")], "regular file"),
        ([(f"{_MACOS_TOP_ROOT}/a/b", b"2"), (f"{_MACOS_TOP_ROOT}/a", b"1")], "file/directory conflict"),
        ([(f"{_MACOS_TOP_ROOT}/Contents/Resources/._LICENSE.txt", b"metadata")], "archive metadata"),
        ([(f"{_MACOS_TOP_ROOT}/__MACOSX/metadata", b"metadata")], "archive metadata"),
        ([(f"{_MACOS_TOP_ROOT}/Contents/Resources/.DS_Store", b"metadata")], "archive metadata"),
    )
    for index, (members, match) in enumerate(cases):
        zip_path = tmp_path / f"attack-{index}.zip"
        _attack_zip(zip_path, members)
        _expect_invalid(zip_path, layout, match)


def test_prepare_rejects_symlink_with_descendant_member(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = tmp_path / "symlink-parent.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        info = zipfile.ZipInfo(f"{_MACOS_TOP_ROOT}/Contents/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "target")
        archive.writestr(f"{_MACOS_TOP_ROOT}/Contents/link/child", b"x")

    _expect_invalid(zip_path, layout, "regular file or symlink")


def test_prepare_rejects_encrypted_and_unsupported_compression(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)

    encrypted = tmp_path / "encrypted.zip"
    _attack_zip(encrypted, [(f"{_MACOS_TOP_ROOT}/x", b"x")])
    raw = bytearray(encrypted.read_bytes())
    central_offset = raw.index(b"PK\x01\x02")
    struct.pack_into("<H", raw, central_offset + 8, 0x1)
    encrypted.write_bytes(bytes(raw))
    _expect_invalid(encrypted, layout, "encrypted")

    bzip2_path = tmp_path / "bzip2.zip"
    with zipfile.ZipFile(bzip2_path, "w") as archive:
        archive.writestr(f"{_MACOS_TOP_ROOT}/x", b"x", compress_type=zipfile.ZIP_BZIP2)
    _expect_invalid(bzip2_path, layout, "compression")


def test_prepare_rejects_windows_illegal_names_and_symlinks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path / "home")
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    windows_layout = public_install.public_runtime_layout("windows", "x64")
    cases = (
        [("nexus_web_ui_runtime/CON", b"x")],
        [("nexus_web_ui_runtime/name.", b"x")],
        [("nexus_web_ui_runtime/name ", b"x")],
        [("nexus_web_ui_runtime/na\x01me", b"x")],
        [("nexus_web_ui_runtime/na:me", b"x")],
    )
    for index, members in enumerate(cases):
        zip_path = tmp_path / f"win-attack-{index}.zip"
        _attack_zip(zip_path, members)
        with pytest.raises(PackageError):
            prepare_runtime_package(
                zip_path=zip_path,
                source=JobSource.LOCAL,
                layout=windows_layout,
                job_id="eeeeeeeeeeeeeeee",
                identity=_identity("windows", "x64"),
                artifact=PackageArtifactInput(),
                hooks=_hooks(),
            )

    symlink_zip = tmp_path / "win-symlink.zip"
    with zipfile.ZipFile(symlink_zip, "w") as archive:
        info = zipfile.ZipInfo("nexus_web_ui_runtime/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "target")
    with pytest.raises(PackageError, match="symlinks"):
        prepare_runtime_package(
            zip_path=symlink_zip,
            source=JobSource.LOCAL,
            layout=windows_layout,
            job_id="eeeeeeeeeeeeeeee",
            identity=_identity("windows", "x64"),
            artifact=PackageArtifactInput(),
            hooks=_hooks(),
        )


def test_prepare_rejects_escaping_macos_symlink(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = tmp_path / "escape-link.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        info = zipfile.ZipInfo(f"{_MACOS_TOP_ROOT}/Contents/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, "../../etc/passwd")
    _expect_invalid(zip_path, layout, "symlink")


@pytest.mark.parametrize("target", ("", ".", "nested//target", "nested/./target"))
def test_prepare_rejects_ambiguous_macos_symlink_targets(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    target: str,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = tmp_path / "ambiguous-link.zip"
    with zipfile.ZipFile(zip_path, "w") as archive:
        info = zipfile.ZipInfo(f"{_MACOS_TOP_ROOT}/Contents/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(info, target)
    _expect_invalid(zip_path, layout, "symlink target")


def test_prepare_detects_corrupt_member_bytes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    app = tmp_path / "src" / _MACOS_TOP_ROOT
    _write_macos_app(app)
    zip_path = tmp_path / "stored.zip"
    _zip_tree(app, _MACOS_TOP_ROOT, zip_path, stored_member="Contents/MacOS/NexusWebUIRuntime")

    with zipfile.ZipFile(zip_path) as archive:
        info = next(item for item in archive.infolist() if item.filename.endswith("MacOS/NexusWebUIRuntime"))
        header_offset = info.header_offset
    raw = bytearray(zip_path.read_bytes())
    name_length, extra_length = struct.unpack_from("<HH", raw, header_offset + 26)
    data_offset = header_offset + 30 + name_length + extra_length
    raw[data_offset] ^= 0xFF
    zip_path.write_bytes(bytes(raw))

    _expect_invalid(zip_path, layout, "corrupt")


def test_prepare_classifies_an_unsafe_existing_staging_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)
    job_id = "0123456789abcdef"
    outside = tmp_path / "outside"
    outside.mkdir()
    layout.staging_dir.mkdir(parents=True)
    os.symlink(outside, layout.staging_path(job_id))

    with pytest.raises(PackageError) as excinfo:
        _prepare(layout, zip_path, job_id=job_id)

    assert excinfo.value.code is model.ErrorCode.INSTALL


def test_prepare_enforces_extract_space_margin(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _macos_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)
    with zipfile.ZipFile(zip_path) as archive:
        declared = sum(info.file_size for info in archive.infolist())

    class _Usage:
        def __init__(self, free: int) -> None:
            self.free = free

    def low_space(path: Path) -> _Usage:
        return _Usage(declared + 256 * 1024 * 1024 - 1)

    monkeypatch.setattr("nexus_web.runtime_downloader.package.shutil.disk_usage", low_space)
    with pytest.raises(PackageError) as excinfo:
        _prepare(layout, zip_path)
    assert excinfo.value.code is model.ErrorCode.SPACE


def test_online_transfer_space_rules_for_same_and_split_volumes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    remaining = 100
    unpacked = 200
    margin = 64 * 1024 * 1024 + 256 * 1024 * 1024

    class _Usage:
        def __init__(self, free: int) -> None:
            self.free = free

    def under_combined(path: Path) -> _Usage:
        return _Usage(remaining + unpacked + margin - 1)

    monkeypatch.setattr("nexus_web.runtime_downloader.package.shutil.disk_usage", under_combined)
    with pytest.raises(PackageError, match="shared"):
        assert_online_transfer_space(
            cache_root=tmp_path / "cache",
            public_root=tmp_path / "public",
            remaining_download_bytes=remaining,
            unpacked_size_bytes=unpacked,
        )

    def at_combined(path: Path) -> _Usage:
        return _Usage(remaining + unpacked + margin)

    monkeypatch.setattr("nexus_web.runtime_downloader.package.shutil.disk_usage", at_combined)
    assert_online_transfer_space(
        cache_root=tmp_path / "cache",
        public_root=tmp_path / "public",
        remaining_download_bytes=remaining,
        unpacked_size_bytes=unpacked,
    )

    def split_volumes(first: Path, second: Path) -> bool:
        return False

    def under_cache(path: Path) -> _Usage:
        return _Usage(remaining + 64 * 1024 * 1024 - 1)

    monkeypatch.setattr("nexus_web.runtime_downloader.package._same_volume", split_volumes)
    monkeypatch.setattr("nexus_web.runtime_downloader.package.shutil.disk_usage", under_cache)
    with pytest.raises(PackageError, match="cache volume"):
        assert_online_transfer_space(
            cache_root=tmp_path / "cache",
            public_root=tmp_path / "public",
            remaining_download_bytes=remaining,
            unpacked_size_bytes=unpacked,
        )

    def under_public(path: Path) -> _Usage:
        return _Usage(unpacked + 256 * 1024 * 1024 - 1)

    monkeypatch.setattr("nexus_web.runtime_downloader.package.shutil.disk_usage", under_public)
    with pytest.raises(PackageError, match="runtime volume"):
        assert_online_transfer_space(
            cache_root=tmp_path / "cache",
            public_root=tmp_path / "public",
            remaining_download_bytes=remaining,
            unpacked_size_bytes=unpacked,
        )


def test_prepared_json_strict_rejection(tmp_path: Path) -> None:
    prepared = PreparedRuntimePackage(
        package_id="pkg-1",
        staging_path=tmp_path / "staging",
        identity=_identity(),
        source_version="local-debug",
        nexus_web_ui_version="0.1.0",
        unpacked_size_bytes=10,
        zip_sha256="a" * 64,
        source=JobSource.LOCAL,
        artifact_id=None,
        artifact_url=None,
        manifest_source_key=None,
        runtime_revision=None,
    )
    path = tmp_path / "prepared.json"
    write_prepared_package(path, prepared)
    payload = json.loads(path.read_text(encoding="utf-8"))

    path.write_text(json.dumps(dict(payload, extra=1)), encoding="utf-8")
    with pytest.raises(PackageError, match="unknown fields"):
        read_prepared_package(path)
    for invalid_schema in (True, 3.0):
        path.write_text(json.dumps(dict(payload, schema_version=invalid_schema)), encoding="utf-8")
        with pytest.raises(PackageError, match="schema_version"):
            read_prepared_package(path)
    path.write_text('{"schema_version": 3, "schema_version": 3}\n', encoding="utf-8")
    with pytest.raises(PackageError):
        read_prepared_package(path)

    for mutated, match in (
        (dict(payload, package_id="../escape"), "package_id"),
        (dict(payload, unpacked_size_bytes=0), "positive"),
        (dict(payload, zip_sha256="bad"), "64 hex"),
    ):
        path.write_text(json.dumps(mutated), encoding="utf-8")
        with pytest.raises(PackageError, match=match):
            read_prepared_package(path)


def test_prepared_json_write_classifies_disk_full(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    prepared = PreparedRuntimePackage(
        package_id="pkg-1",
        staging_path=tmp_path / "staging",
        identity=_identity(),
        source_version="local-debug",
        nexus_web_ui_version="0.1.0",
        unpacked_size_bytes=10,
        zip_sha256="a" * 64,
        source=JobSource.LOCAL,
        artifact_id=None,
        artifact_url=None,
        manifest_source_key=None,
        runtime_revision=None,
    )

    def fail_write(path: Path, text: str, *, durable: bool) -> None:
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr("nexus_web.runtime_downloader.prepared_package.write_json_text_atomic", fail_write)
    with pytest.raises(PackageError) as excinfo:
        write_prepared_package(tmp_path / "prepared.json", prepared)
    assert excinfo.value.code is model.ErrorCode.SPACE


def test_deep_validation_filesystem_failure_is_classified(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    zip_path = _macos_zip(tmp_path)
    layout = _macos_layout(monkeypatch, tmp_path)

    def fail_validation(**kwargs: object) -> bool:
        raise PermissionError("denied")

    monkeypatch.setattr(
        "nexus_web.runtime_downloader.prepared_package.validate_staged_public_runtime_package",
        fail_validation,
    )
    with pytest.raises(PackageError) as excinfo:
        _prepare(layout, zip_path)
    assert excinfo.value.code is model.ErrorCode.INSTALL


class _ZipHandler(http.server.BaseHTTPRequestHandler):
    body: bytes = b""
    manifest: str = ""

    @override
    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        if self.path.startswith("/manifest"):
            payload = type(self).manifest.encode("utf-8")
        else:
            payload = type(self).body
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


@pytest.fixture
def zip_server() -> Iterator[str]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _ZipHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    _ZipHandler.body = b""
    _ZipHandler.manifest = ""


def _wait_for_waiting_state(
    paths: model.JobPaths,
    process: subprocess.Popen[str],
    *,
    after_sequence: int = 0,
) -> model.JobState:
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if paths.state_path.exists():
            try:
                state = model.read_job_state(paths.state_path)
            except model.JobFileError:
                time.sleep(0.05)
                continue
            if state.status is model.TaskStatus.WAITING and state.sequence > after_sequence:
                return state
        if process.poll() is not None:
            raise AssertionError(f"worker exited early: {process.communicate()[1]}")
        time.sleep(0.05)
    process.kill()
    raise AssertionError("worker never reached the prepared waiting state")


def test_worker_local_zip_reaches_prepared_and_stops(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    zip_path = _macos_zip(tmp_path)
    monkeypatch.setenv("NEXUS_WEB_UI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1000,
        source=JobSource.LOCAL,
        identity=_identity(),
        manifest_url=None,
        local_zip_path=str(zip_path),
        supersedes_job_id=None,
    )
    paths = _write_job(tmp_path / "jobs", request)
    env = dict(os.environ)

    process = subprocess.Popen(
        (sys.executable, str(Path(worker.__file__).resolve()), str(paths.job_dir), str(os.getpid())),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        state = _wait_for_waiting_state(paths, process)
        assert state.prepared_dir is not None
        model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL))
        _, stderr = process.communicate(timeout=20)
        assert process.returncode == 0, stderr
    finally:
        if process.poll() is None:
            process.kill()

    prepared = read_prepared_package(paths.prepared_path)
    assert prepared.staging_path.joinpath(_MACOS_TOP_ROOT).is_dir()
    assert (Path(state.prepared_dir) / _MACOS_TOP_ROOT).is_dir()


def test_worker_resume_reuses_valid_prepared_tree_when_source_zip_is_gone(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    zip_path = _macos_zip(tmp_path)
    monkeypatch.setenv("NEXUS_WEB_UI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1000,
        source=JobSource.LOCAL,
        identity=_identity(),
        manifest_url=None,
        local_zip_path=str(zip_path),
        supersedes_job_id=None,
    )
    paths = _write_job(tmp_path / "jobs", request)
    argv = (sys.executable, str(Path(worker.__file__).resolve()), str(paths.job_dir), str(os.getpid()))

    first = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=dict(os.environ))
    try:
        first_state = _wait_for_waiting_state(paths, first)
        model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL))
        _, stderr = first.communicate(timeout=20)
        assert first.returncode == 0, stderr
    finally:
        if first.poll() is None:
            first.kill()

    zip_path.unlink()
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.NONE))
    second = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, env=dict(os.environ))
    try:
        resumed = _wait_for_waiting_state(paths, second, after_sequence=first_state.sequence)
        assert resumed.prepared_dir == first_state.prepared_dir
        model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL))
        _, stderr = second.communicate(timeout=20)
        assert second.returncode == 0, stderr
    finally:
        if second.poll() is None:
            second.kill()


def test_worker_online_zip_reaches_prepared_and_stops(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    zip_server: str,
) -> None:
    zip_path = _macos_zip(tmp_path)
    artifact = _artifact_for(zip_path)
    _ZipHandler.body = zip_path.read_bytes()
    _ZipHandler.manifest = json.dumps(
        {
            "schema_version": 1,
            "packages": [
                {
                    "artifact_id": artifact.artifact_id,
                    "platform": "macos",
                    "arch": "arm64",
                    "cef_version": artifact.cef_version,
                    "chromium_version": artifact.chromium_version,
                    "web_protocol": artifact.web_protocol,
                    "bridge_abi": artifact.bridge_abi,
                    "nexus_web_ui_version": artifact.nexus_web_ui_version,
                    "url": f"{zip_server}/runtime.zip",
                    "size_bytes": artifact.size_bytes,
                    "unpacked_size_bytes": artifact.unpacked_size_bytes,
                    "sha256": artifact.sha256,
                }
            ],
        }
    )
    monkeypatch.setenv("NEXUS_WEB_UI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NEXUS_WEB_UI_CACHE_DIR", str(tmp_path / "cache"))
    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1000,
        source=JobSource.ONLINE,
        identity=_identity(),
        manifest_url=f"{zip_server}/manifest.json",
        local_zip_path=None,
        supersedes_job_id=None,
    )
    paths = _write_job(tmp_path / "jobs", request)
    env = dict(os.environ)

    process = subprocess.Popen(
        (sys.executable, str(Path(worker.__file__).resolve()), str(paths.job_dir), str(os.getpid())),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        state = _wait_for_waiting_state(paths, process)
        assert state.downloaded_bytes == artifact.size_bytes
        model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL))
        _, stderr = process.communicate(timeout=20)
        assert process.returncode == 0, stderr
    finally:
        if process.poll() is None:
            process.kill()

    prepared = read_prepared_package(paths.prepared_path)
    assert prepared.zip_sha256 == artifact.sha256
    assert prepared.staging_path.joinpath(_MACOS_TOP_ROOT).is_dir()
