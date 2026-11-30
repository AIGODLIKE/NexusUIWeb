from __future__ import annotations

import pytest

from nexus_web.contracts.errors import WebSessionError
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
    WebSourceRole,
)
from nexus_web.runtime.source.permissions import (
    validate_browser_navigation_url,
    validate_web_source,
)


def _remote(url: str, *, role: WebSourceRole | None = None) -> WebSourceInfo:
    return WebSourceInfo(kind=WebSourceKind.REMOTE_URL, value=url, source_role=role)


def test_local_source_accepts_without_permission_tokens() -> None:
    source = WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="index.html")

    assert validate_web_source(source) == source


def test_remote_source_accepts_http_and_https_without_permission_tokens() -> None:
    https = _remote("https://example.com/")
    http = _remote("http://example.com/")

    assert validate_web_source(https) == https
    assert validate_web_source(http) == http


def test_remote_source_returns_trimmed_url() -> None:
    source = _remote("  https://example.com/index.html  ")

    result = validate_web_source(source)

    assert result.value == "https://example.com/index.html"


def test_dev_server_role_must_be_loopback() -> None:
    with pytest.raises(WebSessionError) as exc:
        validate_web_source(_remote("http://example.com/", role="dev_server"))
    assert exc.value.code == "dev_server_not_loopback"


def test_remote_page_role_rejects_non_https() -> None:
    with pytest.raises(WebSessionError) as exc:
        validate_web_source(_remote("http://127.0.0.1/", role="remote_page"))
    assert exc.value.code == "unsupported_remote_scheme"


def test_remote_page_role_rejects_plain_loopback() -> None:
    with pytest.raises(WebSessionError) as exc:
        validate_web_source(_remote("https://127.0.0.1/", role="remote_page"))
    assert exc.value.code == "remote_https_loopback"


def test_browser_navigation_accepts_http_and_https_without_permission_tokens() -> None:
    assert validate_browser_navigation_url("https://192.168.1.1/") == "https://192.168.1.1/"
    assert validate_browser_navigation_url("http://example.com/") == "http://example.com/"


@pytest.mark.parametrize("url", ["file:///tmp/index.html", "data:text/plain,hi", "javascript:alert(1)"])
def test_browser_navigation_rejects_non_http_schemes(url: str) -> None:
    with pytest.raises(WebSessionError) as exc:
        validate_browser_navigation_url(url)
    assert exc.value.code == "unsupported_remote_scheme"
