from __future__ import annotations

import ssl
from http.client import HTTPException
from pathlib import Path

import pytest

from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader import transfer as transfer_module
from nexus_web.runtime_downloader.transfer import (
    TransferError,
    open_response,
    read_response_chunk,
)


def test_open_response_uses_default_verified_ssl_context(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    class _FakeResponse:
        status = 200
        headers: dict[str, str] = {}

        def geturl(self) -> str:
            return "https://packages.test/manifest.json"

    def fake_urlopen(request: object, *, timeout: float, context: object) -> _FakeResponse:
        captured["timeout"] = timeout
        captured["context"] = context
        return _FakeResponse()

    monkeypatch.setattr("nexus_web.runtime_downloader.transfer.urlopen", fake_urlopen)

    open_response("https://packages.test/manifest.json", headers={})

    context = captured["context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert captured["timeout"] == 15.0


def test_open_response_wraps_malformed_http_response(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_urlopen(request: object, *, timeout: float, context: object) -> object:
        raise HTTPException("malformed response")

    monkeypatch.setattr(transfer_module, "urlopen", fail_urlopen)

    with pytest.raises(transfer_module.RetryableTransfer, match="malformed response"):
        open_response("https://packages.test/manifest.json", headers={})


def test_url_policy_rejects_http_downgrade_and_non_loopback() -> None:
    from nexus_web.runtime_downloader.transfer import _require_final_response_url, _require_url

    _require_url("https://packages.test/manifest.json", code=model.ErrorCode.NETWORK)
    _require_url("http://127.0.0.1:8080/manifest.json", code=model.ErrorCode.NETWORK)
    _require_url("http://localhost:8080/manifest.json", code=model.ErrorCode.NETWORK)
    with pytest.raises(TransferError):
        _require_url("http://packages.test/manifest.json", code=model.ErrorCode.NETWORK)
    with pytest.raises(TransferError):
        _require_url("not-a-url", code=model.ErrorCode.NO_PACKAGE)
    with pytest.raises(TransferError):
        _require_url("https://:443/manifest.json", code=model.ErrorCode.NO_PACKAGE)
    with pytest.raises(TransferError):
        _require_url("https://packages.test:bad/manifest.json", code=model.ErrorCode.NO_PACKAGE)
    for url in (
        "https://packages.test/a b",
        "https://packages.test/\0",
        "https://packages.test/测试",
        "https://user:pass@packages.test/runtime.zip",
    ):
        with pytest.raises(TransferError):
            _require_url(url, code=model.ErrorCode.NO_PACKAGE)
    _require_final_response_url(
        request_url="http://127.0.0.1:8080/manifest.json",
        response_url="http://localhost:9000/manifest.json",
    )
    with pytest.raises(TransferError, match="HTTPS policy"):
        _require_final_response_url(
            request_url="https://packages.test/manifest.json",
            response_url="http://127.0.0.1:8080/manifest.json",
        )


@pytest.mark.parametrize(
    "error",
    (TimeoutError("timed out"), HTTPException("malformed response")),
    ids=("timeout", "malformed-http"),
)
def test_read_response_chunk_wraps_errors(error: Exception) -> None:
    class _Broken:
        def read(self, size: int) -> bytes:
            raise error

    with pytest.raises(transfer_module.RetryableTransfer):
        read_response_chunk(_Broken(), 10)


def test_speed_sampler_smoothing() -> None:
    current = 0.0

    def monotonic() -> float:
        return current

    from nexus_web.runtime_downloader.artifact_download import _SpeedSampler

    sampler = _SpeedSampler(monotonic)
    sampler.add(0)
    assert sampler.speed == 0.0
    current = 1.0
    sampler.add(1000)
    assert sampler.speed == pytest.approx(1000.0)
    current = 2.0
    sampler.add(3000)
    assert sampler.speed == pytest.approx(1500.0)
    current = 10.0
    # Real stall before any new bytes arrive reports zero speed.
    assert sampler.speed == 0.0
    # Slow progress across the window borrows only the immediately preceding sample.
    sampler.add(4000)
    assert sampler.speed == pytest.approx(125.0)
    current = 11.0
    # Once two samples exist inside the window, the older pre-window sample is ignored.
    sampler.add(6000)
    assert sampler.speed == pytest.approx(2000.0)
    current = 16.0
    # Zero new bytes after a long wait stays at zero speed (real stall).
    sampler.add(6000)
    assert sampler.speed == 0.0


@pytest.mark.parametrize("offset", (0, 512 * 1024), ids=("fresh", "resumed"))
def test_slow_stream_reports_speed_on_first_chunk_from_initial_offset(tmp_path: Path, offset: int) -> None:
    from nexus_web.runtime_downloader.artifact_download import (
        _DownloadContext,
        _stream_response,
    )
    from nexus_web.runtime_downloader.download_cache import artifact_cache_paths
    from qa.tests.runtime.runtime_downloader._transfer_fixtures import _artifact, _hooks, _identity

    chunk_size = 256 * 1024
    total_bytes = offset + 2 * chunk_size
    now = 100.0

    class _SlowResponse:
        def __init__(self) -> None:
            self._remaining = 2

        def read(self, size: int) -> bytes:
            nonlocal now
            assert size == chunk_size
            if self._remaining == 0:
                return b""
            self._remaining -= 1
            now += 4.0  # 256 KiB / 4 s = 64 KiB/s
            return b"x" * chunk_size

    reported: list[tuple[int, int | None, float]] = []
    paths = artifact_cache_paths(tmp_path / "cache", "source-key", "artifact-slow")
    paths.directory.mkdir(parents=True)
    if offset:
        paths.part_path.write_bytes(b"p" * offset)
    artifact = _artifact(artifact_id="artifact-slow", size=total_bytes)
    hooks = _hooks()
    hooks = transfer_module.TransferHooks(
        check_control=hooks.check_control,
        report_stage=hooks.report_stage,
        report_progress=lambda downloaded, total, speed: reported.append((downloaded, total, speed)),
        report_lock_wait=hooks.report_lock_wait,
        sleep=hooks.sleep,
        monotonic=lambda: now,
    )
    _stream_response(
        _SlowResponse(),
        _DownloadContext(
            paths=paths,
            artifact=artifact,
            identity=_identity(),
            source_key="source-key",
            check_space=None,
        ),
        offset=offset,
        etag='"v1"',
        last_modified=None,
        expected_response_bytes=2 * chunk_size,
        hooks=hooks,
    )

    assert len(reported) >= 2
    assert reported[0][:2] == (offset + chunk_size, total_bytes)
    assert reported[0][2] == pytest.approx(64 * 1024)
    assert reported[1][:2] == (total_bytes, total_bytes)
    assert reported[1][2] == pytest.approx(64 * 1024)
