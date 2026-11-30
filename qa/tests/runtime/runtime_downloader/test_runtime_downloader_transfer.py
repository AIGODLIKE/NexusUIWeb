from __future__ import annotations

import ssl
from http.client import HTTPException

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
    sampler.add(4000)
    assert sampler.speed == 0.0
