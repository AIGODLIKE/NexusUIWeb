from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader.artifact_download import download_artifact
from nexus_web.runtime_downloader.transfer import (
    TransferError,
    TransferHooks,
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


def test_download_resumes_from_valid_breakpoint(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(16384)
    script.body = body
    script.etag = '"strong-etag"'
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    half = len(body) // 2
    artifact_key = f"artifact-{artifact.artifact_id}"
    cache_dir.joinpath(f"{artifact_key}.zip.part").write_bytes(body[:half])
    _write_breakpoint_metadata(
        cache_dir / f"{artifact_key}.part.json",
        artifact=artifact,
        source_key=source_key,
        downloaded_bytes=half,
        etag='"strong-etag"',
    )

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
    )

    assert result.zip_path.read_bytes() == body
    ranged = [request for request in script.requests if "Range" in request]
    assert ranged, "expected a Range request"
    assert ranged[0]["Range"] == f"bytes={half}-"
    assert ranged[0]["If-Range"] == '"strong-etag"'


@pytest.mark.parametrize("bad_range", [None, "bytes 0-799/800", "bytes 12-99/800", "invalid"])
def test_rejected_resume_restarts_selected_download_once(
    http_server: _ScriptedHTTPServer, tmp_path: Path, bad_range: str | None
) -> None:
    script = _script(http_server)
    script.body = b"complete runtime" * 50
    script.etag = None
    original_date = "Wed, 21 Oct 2015 07:28:00 GMT"
    script.last_modified = original_date if bad_range else "Thu, 22 Oct 2015 07:28:00 GMT"
    script.content_range_override = bad_range
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(script.body),
        sha256=hashlib.sha256(script.body).hexdigest(),
    )
    key = source_key_for_manifest_url(_server_url(http_server, "/manifest.json"))
    cache = tmp_path / "downloads" / key
    cache.mkdir(parents=True)
    prefix = f"artifact-{artifact.artifact_id}"
    (cache / f"{prefix}.zip.part").write_bytes(script.body[:12])
    _write_breakpoint_metadata(
        cache / f"{prefix}.part.json",
        artifact=artifact,
        source_key=key,
        downloaded_bytes=12,
        last_modified=original_date,
    )
    result = download_artifact(
        artifact=artifact, identity=_identity(), cache_root=tmp_path, source_key=key, hooks=_hooks()
    )
    assert [r.get("Range") for r in script.requests] == ["bytes=12-", None]
    assert result.zip_path.read_bytes() == script.body


def test_second_rejected_breakpoint_is_removed_before_manual_retry(
    http_server: _ScriptedHTTPServer, tmp_path: Path
) -> None:
    script = _script(http_server)
    script.body = b"x" * 8192
    script.statuses = [416]
    script.close_after = 3000
    script.etag = '"first"'
    artifact = _artifact(url=_server_url(http_server, "/runtime.zip"), size=len(script.body))
    key = "src"
    root = tmp_path / "downloads" / key
    root.mkdir(parents=True)
    prefix = f"artifact-{artifact.artifact_id}"
    part = root / f"{prefix}.zip.part"
    metadata = root / f"{prefix}.part.json"
    part.write_bytes(b"x" * 12)
    _write_breakpoint_metadata(metadata, artifact=artifact, source_key=key, downloaded_bytes=12, etag='"old"')

    def change_validator(_seconds: float) -> None:
        script.etag = '"second"'
        script.close_after = None

    with pytest.raises(TransferError, match="ETag"):
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path,
            source_key=key,
            hooks=replace(_hooks(), sleep=change_validator),
        )
    assert [r.get("Range") for r in script.requests] == ["bytes=12-", None, "bytes=3000-"]
    assert not part.exists() and not metadata.exists()
    result = download_artifact(
        artifact=artifact, identity=_identity(), cache_root=tmp_path, source_key=key, hooks=_hooks()
    )
    assert "Range" not in script.requests[-1]
    assert result.zip_path.read_bytes() == script.body


def test_download_restarts_when_breakpoint_metadata_has_no_part(
    http_server: _ScriptedHTTPServer, tmp_path: Path
) -> None:
    script = _script(http_server)
    body = os.urandom(4096)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    artifact_key = f"artifact-{artifact.artifact_id}"
    metadata_path = cache_dir / f"{artifact_key}.part.json"
    _write_breakpoint_metadata(
        metadata_path,
        artifact=artifact,
        source_key=source_key,
        downloaded_bytes=len(body) // 2,
        etag='"stale-etag"',
    )
    remaining_checks: list[int] = []

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
        check_space=remaining_checks.append,
    )

    assert result.zip_path.read_bytes() == body
    assert all("Range" not in request for request in script.requests)
    assert remaining_checks == [artifact.size_bytes]
    assert not metadata_path.exists()


def test_download_discards_unreadable_breakpoint_and_restarts(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(4096)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    artifact_key = f"artifact-{artifact.artifact_id}"
    part_path = cache_dir / f"{artifact_key}.zip.part"
    metadata_path = cache_dir / f"{artifact_key}.part.json"
    part_path.write_bytes(body[:512])
    metadata_path.write_bytes(b"\xff\xfe\xfa")

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
    )

    assert result.zip_path.read_bytes() == body
    assert all("Range" not in request for request in script.requests)
    assert not part_path.exists()
    assert not metadata_path.exists()


def test_partial_response_body_cannot_exceed_content_range_without_content_length(
    http_server: _ScriptedHTTPServer,
    tmp_path: Path,
) -> None:
    script = _script(http_server)
    body = os.urandom(8192)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = "src"
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    half = len(body) // 2
    artifact_key = f"artifact-{artifact.artifact_id}"
    part_path = cache_dir / f"{artifact_key}.zip.part"
    part_path.write_bytes(body[:half])
    _write_breakpoint_metadata(
        cache_dir / f"{artifact_key}.part.json",
        artifact=artifact,
        source_key=source_key,
        downloaded_bytes=half,
    )
    script.content_range_override = f"bytes {half}-{half + 99}/{len(body)}"
    script.content_lengths = ()

    result = download_artifact(
        artifact=artifact, identity=_identity(), cache_root=tmp_path / "cache", source_key=source_key, hooks=_hooks()
    )
    assert [request.get("Range") for request in script.requests] == [f"bytes={half}-", None]
    assert result.zip_path.read_bytes() == body
    assert not part_path.exists()


def test_download_discards_breakpoint_on_hash_mismatch(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(4096)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    artifact_key = f"artifact-{artifact.artifact_id}"
    cache_dir.joinpath(f"{artifact_key}.zip.part").write_bytes(body[:128])
    _write_breakpoint_metadata(
        cache_dir / f"{artifact_key}.part.json",
        artifact=artifact,
        source_key=source_key,
        downloaded_bytes=128,
        sha256="0" * 64,
    )

    remaining_checks: list[int] = []
    download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
        check_space=remaining_checks.append,
    )

    assert all("Range" not in request for request in script.requests), "stale breakpoint must be discarded"
    assert remaining_checks[0] == artifact.size_bytes


def test_download_uses_actual_part_size_over_metadata(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(4096)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    cache_dir = tmp_path / "cache" / "downloads" / source_key
    cache_dir.mkdir(parents=True)
    artifact_key = f"artifact-{artifact.artifact_id}"
    cache_dir.joinpath(f"{artifact_key}.zip.part").write_bytes(body[:512])
    _write_breakpoint_metadata(
        cache_dir / f"{artifact_key}.part.json",
        artifact=artifact,
        source_key=source_key,
        downloaded_bytes=999999,
    )

    download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
    )

    ranged = [request for request in script.requests if "Range" in request]
    assert ranged and ranged[0]["Range"] == "bytes=512-"


def test_download_promotes_complete_breakpoint_without_network(
    http_server: _ScriptedHTTPServer, tmp_path: Path
) -> None:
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
    artifact_key = f"artifact-{artifact.artifact_id}"
    cache_dir.joinpath(f"{artifact_key}.zip.part").write_bytes(body)
    _write_breakpoint_metadata(
        cache_dir / f"{artifact_key}.part.json",
        artifact=artifact,
        source_key=source_key,
        downloaded_bytes=len(body),
    )

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key=source_key,
        hooks=_hooks(),
    )

    assert result.zip_path.read_bytes() == body
    assert script.requests == []


def test_range_unsatisfiable_accepts_only_complete_matching_breakpoint() -> None:
    from nexus_web.runtime_downloader.artifact_download import _handle_range_unsatisfiable, _RestartFromZero

    class _Response:
        def __init__(self, content_range: str | None) -> None:
            self.headers = {} if content_range is None else {"Content-Range": content_range}

    artifact = _artifact(size=2048)
    _handle_range_unsatisfiable(_Response("bytes */2048"), artifact=artifact, offset=2048)

    for content_range, offset in (
        (None, 2048),
        ("bytes */1024", 2048),
        ("bytes */2048", 1024),
        ("bytes */" + "9" * 1000, 2048),
    ):
        with pytest.raises(_RestartFromZero):
            _handle_range_unsatisfiable(_Response(content_range), artifact=artifact, offset=offset)


def test_download_rejects_wrong_content_length_and_excess_bytes(
    http_server: _ScriptedHTTPServer, tmp_path: Path
) -> None:
    script = _script(http_server)
    body = os.urandom(2048)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )

    script.content_lengths = (str(len(body) + 10),)
    with pytest.raises(TransferError) as excinfo:
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache-a",
            source_key="src",
            hooks=_hooks(),
        )
    assert excinfo.value.code is model.ErrorCode.NETWORK

    script.content_lengths = None
    script.extra_bytes = 5
    with pytest.raises(TransferError) as excinfo:
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache-b",
            source_key="src",
            hooks=_hooks(),
        )
    assert excinfo.value.code is model.ErrorCode.NETWORK


def test_download_rejects_unexpected_content_encoding(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    script.body = os.urandom(256)
    script.content_encoding = "gzip"
    artifact = _artifact(url=_server_url(http_server, "/runtime.zip"), size=256)

    with pytest.raises(TransferError, match="Content-Encoding"):
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache",
            source_key="src",
            hooks=_hooks(),
        )


def test_download_retries_transient_errors_then_fails(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(1024)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    script.statuses = [500, 429, 408]

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key="src",
        hooks=_hooks(),
    )
    assert result.zip_path.read_bytes() == body
    assert len(script.requests) == 4

    script.statuses = [500, 500, 500, 500, 500]
    with pytest.raises(TransferError) as excinfo:
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache-2",
            source_key="src",
            hooks=_hooks(),
        )
    assert excinfo.value.code is model.ErrorCode.NETWORK
    assert len(script.requests) == 4 + 4


def test_download_client_error_fails_without_retry(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    script.statuses = [403]
    artifact = _artifact(url=_server_url(http_server, "/runtime.zip"), size=64)

    with pytest.raises(TransferError) as excinfo:
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache",
            source_key="src",
            hooks=_hooks(),
        )
    assert excinfo.value.code is model.ErrorCode.NETWORK
    assert len(script.requests) == 1


def test_download_resumes_after_early_close(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(8192)
    script.body = body
    script.etag = '"retry-etag"'
    script.close_after = 3000
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )

    def remove_close_after() -> None:
        script.close_after = None

    hooks = _hooks()
    original_sleep = hooks.sleep

    def sleep_and_fix(seconds: float) -> None:
        remove_close_after()
        original_sleep(seconds)

    hooks = TransferHooks(
        check_control=hooks.check_control,
        report_stage=hooks.report_stage,
        report_progress=hooks.report_progress,
        report_lock_wait=hooks.report_lock_wait,
        sleep=sleep_and_fix,
        monotonic=hooks.monotonic,
    )

    result = download_artifact(
        artifact=artifact,
        identity=_identity(),
        cache_root=tmp_path / "cache",
        source_key="src",
        hooks=hooks,
    )

    assert result.zip_path.read_bytes() == body
    ranged = [request for request in script.requests if "Range" in request]
    assert ranged
    assert ranged[0]["If-Range"] == '"retry-etag"'


def test_partial_response_allows_an_omitted_saved_validator_but_rejects_a_mismatch() -> None:
    from nexus_web.runtime_downloader.artifact_download import _require_response_validators

    class _Response:
        headers: dict[str, str] = {}

    _require_response_validators(_Response(), etag='"saved"', last_modified=None)
    _require_response_validators(
        _Response(),
        etag=None,
        last_modified="Wed, 21 Oct 2015 07:28:00 GMT",
    )

    class _MismatchedETag:
        headers = {"ETag": '"changed"'}

    with pytest.raises(TransferError, match="ETag"):
        _require_response_validators(_MismatchedETag(), etag='"saved"', last_modified=None)

    class _MismatchedDate:
        headers = {"Last-Modified": "Thu, 22 Oct 2015 07:28:00 GMT"}

    with pytest.raises(TransferError, match="Last-Modified"):
        _require_response_validators(
            _MismatchedDate(),
            etag=None,
            last_modified="Wed, 21 Oct 2015 07:28:00 GMT",
        )


def test_partial_response_can_add_a_strong_etag_to_a_matching_date_breakpoint() -> None:
    from nexus_web.runtime_downloader.artifact_download import _require_response_validators

    class _Response:
        headers = {
            "ETag": '"new-strong-validator"',
            "Last-Modified": "Wed, 21 Oct 2015 07:28:00 GMT",
        }

    _require_response_validators(
        _Response(),
        etag=None,
        last_modified="Wed, 21 Oct 2015 07:28:00 GMT",
    )


def test_partial_response_rejects_end_beyond_manifest_total() -> None:
    from nexus_web.runtime_downloader.artifact_download import _parse_validated_content_range

    class _Response:
        headers = {"Content-Range": "bytes 10-100/100"}

    with pytest.raises(TransferError, match="Content-Range"):
        _parse_validated_content_range(_Response(), artifact=_artifact(size=100), offset=10)

    class _OversizedIntegerResponse:
        headers = {"Content-Range": "bytes 10-20/" + "9" * 1000}

    with pytest.raises(TransferError, match="invalid integer"):
        _parse_validated_content_range(_OversizedIntegerResponse(), artifact=_artifact(size=100), offset=10)


@pytest.mark.parametrize("value", ["9" * 1000, "+100", "1_00"])
def test_content_length_rejects_invalid_integers(value: str) -> None:
    from nexus_web.runtime_downloader.artifact_download import (
        _require_content_length,
        _RestartFromZero,
        _validate_partial_response,
    )

    class _Response:
        headers = {"Content-Length": value, "Content-Range": "bytes 1-100/101"}

    with pytest.raises(TransferError, match="Content-Length"):
        _require_content_length(_Response(), 100)
    with pytest.raises(_RestartFromZero, match="Content-Length"):
        _validate_partial_response(_Response(), artifact=_artifact(size=101), offset=1, etag=None, last_modified=None)


def test_pause_persists_breakpoint_and_keeps_part(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(600 * 1024)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    pause_after = 3
    checks: list[int] = []

    def control(stage: model.WorkStage) -> None:
        checks.append(1)
        if len(checks) >= pause_after:
            raise model.PauseRequested

    hooks = TransferHooks(
        check_control=control,
        report_stage=lambda stage: None,
        report_progress=lambda downloaded, total, speed: None,
        report_lock_wait=lambda: None,
        sleep=lambda seconds: None,
        monotonic=time.monotonic,
    )

    with pytest.raises(model.PauseRequested):
        download_artifact(
            artifact=artifact,
            identity=_identity(),
            cache_root=tmp_path / "cache",
            source_key="src",
            hooks=hooks,
        )

    cache_dir = tmp_path / "cache" / "downloads" / "src"
    part_path = cache_dir / f"artifact-{artifact.artifact_id}.zip.part"
    metadata_path = cache_dir / f"artifact-{artifact.artifact_id}.part.json"
    assert part_path.is_file()
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    assert metadata["downloaded_bytes"] == part_path.stat().st_size
    assert 0 < part_path.stat().st_size < len(body)


@pytest.mark.parametrize("offset", (0, 3))
def test_repeated_range_rejection_terminates_after_one_full_restart(
    http_server: _ScriptedHTTPServer, tmp_path: Path, offset: int
) -> None:
    script = _script(http_server)
    script.statuses = [416] * 4
    artifact = _artifact(url=_server_url(http_server, "/runtime.zip"), size=16)
    source_key = source_key_for_manifest_url("http://127.0.0.1/manifest.json")
    if offset:
        root = tmp_path / "downloads" / source_key
        root.mkdir(parents=True)
        (root / f"artifact-{artifact.artifact_id}.zip.part").write_bytes(b"x" * offset)
        _write_breakpoint_metadata(
            root / f"artifact-{artifact.artifact_id}.part.json",
            artifact=artifact,
            source_key=source_key,
            downloaded_bytes=offset,
            etag='"original"',
        )
    with pytest.raises(TransferError, match="HTTP 416"):
        download_artifact(
            artifact=artifact, identity=_identity(), cache_root=tmp_path, source_key=source_key, hooks=_hooks()
        )
    assert len(script.requests) == (2 if offset else 1)
