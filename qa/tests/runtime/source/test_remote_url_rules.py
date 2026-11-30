from __future__ import annotations

from urllib.parse import urlsplit

import pytest

from nexus_web.contracts.errors import WebSessionError
from nexus_web.runtime.source.remote_url_rules import (
    MAX_REMOTE_URL_LENGTH,
    is_loopback_host,
    normalize_browser_navigation_url,
    validate_remote_authority,
)


@pytest.mark.parametrize(
    "hostname",
    [
        "localhost",
        "localhost.",
        "127.0.0.1",
        "127.0.0.2",
        "127.255.255.255",
        "::1",
    ],
)
def test_is_loopback_host_detects_ordinary_loopback(hostname: str) -> None:
    assert is_loopback_host(hostname) is True


@pytest.mark.parametrize(
    "hostname",
    [
        "example.com",
        "8.8.8.8",
        "192.168.1.1",
        "127.1",
        "2130706433",
        "0x7f000001",
        "0177.0.0.1",
        "12%37.0.0.1",
        "127%2e0%2e0%2e1",
        "::ffff:127.0.0.1",
        "::127.0.0.1",
        "",
        None,
    ],
)
def test_is_loopback_host_ignores_browser_equivalent_forms(hostname: str | None) -> None:
    assert is_loopback_host(hostname) is False


def test_normalize_rejects_empty_url() -> None:
    with pytest.raises(WebSessionError) as exc:
        normalize_browser_navigation_url("   ")
    assert exc.value.code == "invalid_navigation_url"


def test_normalize_rejects_nul() -> None:
    with pytest.raises(WebSessionError) as exc:
        normalize_browser_navigation_url("https://example.com/\x00")
    assert exc.value.code == "invalid_navigation_url"


def test_normalize_rejects_overlong_url() -> None:
    overlong = "https://example.com/" + "a" * MAX_REMOTE_URL_LENGTH
    with pytest.raises(WebSessionError) as exc:
        normalize_browser_navigation_url(overlong)
    assert exc.value.code == "invalid_navigation_url"


def test_normalize_defaults_https_for_bare_public_host() -> None:
    assert normalize_browser_navigation_url("example.com").startswith("https://")


def test_normalize_defaults_http_for_plain_loopback() -> None:
    assert normalize_browser_navigation_url("127.0.0.1:8080").startswith("http://")


def test_normalize_defaults_https_for_encoded_loopback_form() -> None:
    assert normalize_browser_navigation_url("12%37.0.0.1:8080").startswith("https://")


@pytest.mark.parametrize(
    "url",
    [
        "https://",
        "https://user:pass@example.com/",
        "https://example.com:0/",
        "https://exa mple.com/",
        "https://%zz.example.com/",
    ],
)
def test_validate_remote_authority_rejects_invalid_authority(url: str) -> None:
    with pytest.raises(WebSessionError) as exc:
        validate_remote_authority(urlsplit(url), allow_loopback=False)
    assert exc.value.code == "invalid_remote_url"


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/",
        "https://[::1]/",
    ],
)
def test_validate_remote_authority_rejects_plain_loopback_when_disallowed(url: str) -> None:
    with pytest.raises(WebSessionError) as exc:
        validate_remote_authority(urlsplit(url), allow_loopback=False)
    assert exc.value.code == "remote_https_loopback"


@pytest.mark.parametrize(
    "url",
    [
        "https://192.168.1.1/",
        "https://169.254.169.254/",
        "https://[fc00::1]/",
        "https://12%37.0.0.1/",
        "https://127%2e0%2e0%2e1/",
        "https://[2002:7f00:1::]/",
        "https://[64:ff9b::7f00:1]/",
    ],
)
def test_validate_remote_authority_allows_non_public_and_encoded_forms(url: str) -> None:
    assert validate_remote_authority(urlsplit(url), allow_loopback=False)
