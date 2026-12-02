from __future__ import annotations

import hashlib
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader.artifact_download import download_artifact
from nexus_web.runtime_downloader.download_cache import (
    ArtifactCachePaths,
    artifact_cache_paths,
    artifact_download_cache_present,
    clear_artifact_download_cache,
)
from nexus_web.runtime_downloader.transfer import (
    RemoteArtifact,
    TransferError,
    TransferHooks,
    normalize_response_validator,
    source_key_for_manifest_url,
)
from qa.tests.runtime.runtime_downloader._transfer_fixtures import (
    _artifact,
    _hooks,
    _identity,
    _script,
    _ScriptedHTTPServer,
    _server_url,
    _write_breakpoint_metadata,
)
from qa.tests.runtime.runtime_downloader._transfer_fixtures import http_server as http_server


@pytest.mark.parametrize(
    ("etag", "last_modified", "expected"),
    (
        ('"strong"', None, ('"strong"', None)),
        ('W/"weak"', "Wed, 21 Oct 2015 07:28:00 GMT", (None, "Wed, 21 Oct 2015 07:28:00 GMT")),
        ("unquoted", None, (None, None)),
        ("", "not-a-date", (None, None)),
    ),
)
def test_response_validator_accepts_only_if_range_safe_values(
    etag: str | None,
    last_modified: str | None,
    expected: tuple[str | None, str | None],
) -> None:
    assert normalize_response_validator(etag, last_modified) == expected


def test_download_fresh_artifact_writes_verified_zip(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(8192)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )

    stages: list[model.WorkStage] = []
    hooks = _hooks()
    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key_for_manifest_url("http://127.0.0.1/manifest.json"),
        hooks=TransferHooks(
            check_control=hooks.check_control,
            report_stage=stages.append,
            report_progress=hooks.report_progress,
            report_lock_wait=hooks.report_lock_wait,
            sleep=hooks.sleep,
            monotonic=hooks.monotonic,
        ),
    )

    assert result.zip_path.read_bytes() == body
    assert result.sha256 == artifact.sha256
    assert not result.zip_path.with_suffix(".zip.part").exists()
    assert not result.zip_path.parent.joinpath(f"artifact-{artifact.artifact_id}.part.json").exists()
    assert stages[-1] is model.WorkStage.VERIFY


def test_download_rejects_zero_byte_artifact_before_cache_write(tmp_path: Path) -> None:
    cache_root = tmp_path / "cache"

    with pytest.raises(TransferError, match="size must be positive") as excinfo:
        download_artifact(
            artifact=_artifact(size=0),
            identity=_identity(),
            cache_root=cache_root,
            source_key="src",
            hooks=_hooks(),
        )

    assert excinfo.value.code is model.ErrorCode.INVALID_PACKAGE
    assert not cache_root.exists()


def test_download_cache_cleanup_is_scoped_and_idempotent(tmp_path: Path) -> None:
    cache_root = tmp_path / "cache"
    download = cache_root / "downloads" / "source" / "artifact-runtime.zip"
    unrelated = cache_root / "browser" / "state.bin"
    download.parent.mkdir(parents=True)
    unrelated.parent.mkdir(parents=True)
    download.write_bytes(b"runtime")
    unrelated.write_bytes(b"browser")

    assert artifact_download_cache_present(cache_root) is True
    assert clear_artifact_download_cache(cache_root) is True
    assert artifact_download_cache_present(cache_root) is False
    assert unrelated.read_bytes() == b"browser"
    assert clear_artifact_download_cache(cache_root) is False


def test_download_cache_cleanup_unlinks_symlink_without_touching_target(tmp_path: Path) -> None:
    cache_root = tmp_path / "cache"
    external = tmp_path / "external"
    external.mkdir()
    payload = external / "keep.bin"
    payload.write_bytes(b"keep")
    cache_root.mkdir()
    (cache_root / "downloads").symlink_to(external, target_is_directory=True)

    assert artifact_download_cache_present(cache_root) is True
    assert clear_artifact_download_cache(cache_root) is True
    assert not (cache_root / "downloads").exists()
    assert payload.read_bytes() == b"keep"


def test_verified_zip_remains_locked_until_its_reader_releases_it(
    http_server: _ScriptedHTTPServer, tmp_path: Path
) -> None:
    script = _script(http_server)
    script.body = b"verified runtime"
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(script.body),
        sha256=hashlib.sha256(script.body).hexdigest(),
    )
    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path,
        source_key="source",
        hooks=_hooks(),
        retain_lock=True,
    )
    assert result.lease is not None
    lock_path = result.lease.path
    try:
        with pytest.raises(OSError, match="in use"):
            clear_artifact_download_cache(tmp_path)
        assert result.zip_path.read_bytes() == script.body
    finally:
        result.lease.release()
    assert clear_artifact_download_cache(tmp_path)
    assert lock_path.is_file()
    assert not artifact_download_cache_present(tmp_path)


def test_download_reuses_complete_zip_without_network(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(2048)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    zip_path = cache_dir / f"artifact-{artifact.artifact_id}.zip"
    zip_path.write_bytes(body)

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
    )

    assert result.zip_path.samefile(zip_path)
    assert script.requests == []


def test_download_deletes_corrupt_zip_and_redownloads(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(2048)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    zip_path = cache_dir / f"artifact-{artifact.artifact_id}.zip"
    zip_path.write_bytes(b"corrupt")

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
    )

    assert result.zip_path.read_bytes() == body
    assert len(script.requests) == 1


def _saved_breakpoint(cache: Path, artifact: RemoteArtifact, prefix: bytes) -> ArtifactCachePaths:
    paths = artifact_cache_paths(cache, "src", artifact.artifact_id)
    paths.directory.mkdir(parents=True)
    paths.part_path.write_bytes(prefix)
    _write_breakpoint_metadata(
        paths.part_json_path, artifact=artifact, source_key="src", downloaded_bytes=len(prefix), etag='"original"'
    )
    return paths


@pytest.mark.parametrize("lengths", (None, (), ("4096", "4096")))
def test_download_range_ignored_rewrites_from_zero(
    http_server: _ScriptedHTTPServer, tmp_path: Path, lengths: tuple[str, ...] | None
) -> None:
    script = _script(http_server)
    body = os.urandom(4096)
    script.body = body
    script.honor_range = False
    script.content_lengths = lengths
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    prefix = b"stale-prefix"
    paths = _saved_breakpoint(tmp_path, artifact, prefix)
    remaining_checks: list[int] = []

    def check_space(remaining: int) -> None:
        remaining_checks.append(remaining)
        occupied = paths.part_path.stat().st_size if paths.part_path.exists() else 0
        assert remaining <= artifact.size_bytes - occupied

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path,
        source_key="src",
        hooks=_hooks(),
        check_space=check_space,
    )

    assert result.zip_path.read_bytes() == body
    assert remaining_checks == [artifact.size_bytes - len(prefix), artifact.size_bytes]
    assert [request.get("Range") for request in script.requests] == [f"bytes={len(prefix)}-"]


@pytest.mark.parametrize("lengths", (("257",), ("256", "255"), ("2_56",), ("+256",)))
def test_invalid_full_response_preserves_breakpoint(
    http_server: _ScriptedHTTPServer, tmp_path: Path, lengths: tuple[str, ...]
) -> None:
    script = _script(http_server)
    script.body = b"x" * 256
    script.honor_range = False
    script.content_lengths = lengths
    artifact = _artifact(url=_server_url(http_server, "/runtime.zip"), size=len(script.body))
    prefix = script.body[:64]
    paths = _saved_breakpoint(tmp_path, artifact, prefix)
    original_metadata = paths.part_json_path.read_bytes()
    remaining_checks: list[int] = []
    with pytest.raises(TransferError, match="Content-Length"):
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path,
            source_key="src",
            hooks=_hooks(),
            check_space=remaining_checks.append,
        )
    assert remaining_checks == [artifact.size_bytes - len(prefix)]
    assert paths.part_path.read_bytes() == prefix
    assert paths.part_json_path.read_bytes() == original_metadata
    assert not paths.zip_path.exists()


def test_pause_while_waiting_for_full_response_preserves_progress(
    http_server: _ScriptedHTTPServer, tmp_path: Path
) -> None:
    script = _script(http_server)
    script.body = b"x" * 256
    script.honor_range = False
    artifact = _artifact(url=_server_url(http_server, "/runtime.zip"), size=len(script.body))
    prefix = script.body[:64]
    paths = _saved_breakpoint(tmp_path, artifact, prefix)
    original_metadata = paths.part_json_path.read_bytes()

    def pause_after_request(stage: model.WorkStage) -> None:
        if stage is model.WorkStage.DOWNLOAD and script.requests:
            raise model.PauseRequested

    reported: list[int] = []

    def record_progress(downloaded: int, total: int | None, speed: float) -> None:
        reported.append(downloaded)

    hooks = replace(_hooks(), check_control=pause_after_request, report_progress=record_progress)
    with pytest.raises(model.PauseRequested):
        download_artifact(artifact=artifact, identity=_identity(), cache_root=tmp_path, source_key="src", hooks=hooks)
    assert reported[-1] == len(prefix)
    assert paths.part_path.read_bytes() == prefix
    assert paths.part_json_path.read_bytes() == original_metadata
    script.honor_range = True
    result = download_artifact(
        artifact=artifact, identity=_identity(), cache_root=tmp_path, source_key="src", hooks=_hooks()
    )
    assert result.zip_path.read_bytes() == script.body
    assert [req.get("Range") for req in script.requests] == ["bytes=64-", "bytes=64-"]
    assert script.requests[-1].get("If-Range") == '"original"'


def test_download_hash_mismatch_discards_cache_and_reports_invalid(
    http_server: _ScriptedHTTPServer, tmp_path: Path
) -> None:
    script = _script(http_server)
    body = os.urandom(1024)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256="0" * 64,
    )

    with pytest.raises(TransferError) as excinfo:
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache",
            source_key="src",
            hooks=_hooks(),
        )

    assert excinfo.value.code is model.ErrorCode.INVALID_PACKAGE
    cache_dir = tmp_path / "cache" / "downloads" / "src"
    assert not cache_dir.joinpath(f"artifact-{artifact.artifact_id}.zip.part").exists()
    assert not cache_dir.joinpath(f"artifact-{artifact.artifact_id}.part.json").exists()


def test_download_waits_for_artifact_lock(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(512)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = "src"
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    lock_path = cache_dir / f"artifact-{artifact.artifact_id}.lock"
    zip_path = cache_dir / f"artifact-{artifact.artifact_id}.zip"
    zip_path.write_bytes(b"corrupt")
    waited: list[bool] = []

    def release_after_observing_cache(_seconds: float) -> None:
        assert zip_path.read_bytes() == b"corrupt"
        holder.release()

    hooks = TransferHooks(
        check_control=lambda stage: None,
        report_stage=lambda stage: None,
        report_progress=lambda downloaded, total, speed: None,
        report_lock_wait=lambda: waited.append(True),
        sleep=release_after_observing_cache,
        monotonic=time.monotonic,
    )
    holder = SystemFileLock(lock_path)
    holder.acquire()
    try:
        result = download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache",
            source_key=source_key,
            hooks=hooks,
        )
    finally:
        if holder.held:
            holder.release()

    assert waited
    assert result.zip_path.read_bytes() == body


def test_artifact_cache_filename_survives_windows_reserved_names(tmp_path: Path) -> None:
    artifact = _artifact(artifact_id="CON", size=16, sha256=hashlib.sha256(b"x" * 16).hexdigest())

    with pytest.raises(TransferError):
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache",
            source_key="src",
            hooks=_hooks(),
        )

    cache_dir = tmp_path / "cache" / "downloads" / "src"
    assert cache_dir.joinpath("artifact-CON.lock").exists()


def test_cache_clear_reports_payload_created_during_cleanup(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    original = cache / "downloads" / "source" / "artifact-first.zip"
    original.parent.mkdir(parents=True)
    original.write_bytes(b"cached")
    late = original.with_name("artifact-late.zip")
    unlink = Path.unlink

    def unlink_and_create(path: Path, *, missing_ok: bool = False) -> None:
        is_original = path.samefile(original)
        unlink(path, missing_ok=missing_ok)
        if is_original:
            late.write_bytes(b"downloaded concurrently")

    monkeypatch.setattr(Path, "unlink", unlink_and_create)
    with pytest.raises(OSError, match="incomplete"):
        clear_artifact_download_cache(cache)
    assert late.read_bytes() == b"downloaded concurrently"
