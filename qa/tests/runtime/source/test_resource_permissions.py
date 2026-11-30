from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from nexus_web.api import dev_server, remote_page
from nexus_web.contracts.errors import WebSessionError
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.runtime.source import resource_resolver
from nexus_web.runtime.source.permissions import validate_browser_navigation_url
from nexus_web.sharing import shared_slot_key


def test_resource_roots_use_web_shared_store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root_path = tmp_path / "web-root"
    root_path.mkdir()
    store: dict[str, object] = {}
    calls: list[tuple[str, str]] = []

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del factory
        calls.append((namespace, name))
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)

    resource_resolver.register_web_resource_root(
        client_key="client.resources",
        plugin_id="plugin.resources",
        root_id="assets",
        root_path=root_path,
    )

    assert {shared_slot_key(namespace, name) for namespace, name in calls} == {"nexus_web.runtime.resource_roots"}


def test_local_origin_is_stable_isolated_and_never_leaks_identity() -> None:
    first = resource_resolver.local_origin(plugin_id="plugin.a", client_key="client.a", root_id="assets")
    assert resource_resolver.is_local_origin_host(first)
    assert first == resource_resolver.local_origin(plugin_id="plugin.a", client_key="client.a", root_id="assets")
    assert first.startswith(resource_resolver.LOCAL_ORIGIN_PREFIX)
    assert first.endswith(resource_resolver.LOCAL_ORIGIN_SUFFIX)
    assert "plugin.a" not in first
    assert "client.a" not in first
    assert "assets" not in first

    others = {
        resource_resolver.local_origin(plugin_id="plugin.b", client_key="client.a", root_id="assets"),
        resource_resolver.local_origin(plugin_id="plugin.a", client_key="client.b", root_id="assets"),
        resource_resolver.local_origin(plugin_id="plugin.a", client_key="client.a", root_id="other"),
    }
    assert first not in others
    assert len(others) == 3

    assert not resource_resolver.is_local_origin_host("resource")
    assert not resource_resolver.is_local_origin_host("upload")
    assert not resource_resolver.is_local_origin_host(first.upper())
    assert not resource_resolver.is_local_origin_host("local-abc.localhost")
    assert not resource_resolver.is_local_origin_host("local-abc.invalid")
    assert not resource_resolver.is_local_origin_host("")


def test_resolve_web_source_percent_encodes_local_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root_path = tmp_path / "web-root"
    root_path.mkdir()
    (root_path / "page one.html").write_text("<!doctype html>", encoding="utf-8")
    store: dict[str, object] = {}

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)
    resource_resolver.register_web_resource_root(
        client_key="client.resources",
        plugin_id="plugin.resources",
        root_id="assets",
        root_path=root_path,
    )
    source = resource_resolver.resolve_web_source(
        client_key="client.resources",
        plugin_id="plugin.resources",
        source=WebSourceInfo(
            kind=WebSourceKind.LOCAL_PLUGIN,
            value="nexus-web://assets/page%20one.html",
        ),
    )
    origin = resource_resolver.local_origin(
        plugin_id="plugin.resources",
        client_key="client.resources",
        root_id="assets",
    )
    assert source.value == f"http://{origin}/page%20one.html"
    assert "file:" not in source.value


def test_local_resource_resolution_uses_virtual_localhost(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    root_path = tmp_path / "web-root"
    root_path.mkdir()
    index = root_path / "index.html"
    index.write_text("<!doctype html>", encoding="utf-8")
    store: dict[str, object] = {}

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)
    resource_resolver.register_web_resource_root(
        client_key="client.resources",
        plugin_id="plugin.resources",
        root_id="assets",
        root_path=root_path,
    )

    source = resource_resolver.resolve_web_source(
        client_key="client.resources",
        plugin_id="plugin.resources",
        source=WebSourceInfo(
            kind=WebSourceKind.LOCAL_PLUGIN,
            value="nexus-web://assets/index.html",
        ),
    )

    # The resolved source is a virtual localhost URL, not a file:// path.
    # The origin is stable for the same plugin/client/root and never exposes
    # the disk path, client key, or root id.
    expected_origin = resource_resolver.local_origin(
        plugin_id="plugin.resources",
        client_key="client.resources",
        root_id="assets",
    )
    assert source.value == f"http://{expected_origin}/index.html"
    assert resource_resolver.is_local_origin_host(expected_origin)
    assert source.resource_root_id == "assets"


def test_local_resource_roots_are_plugin_scoped_for_same_client_key(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    first_root = tmp_path / "first-root"
    second_root = tmp_path / "second-root"
    first_root.mkdir()
    second_root.mkdir()
    first_index = first_root / "index.html"
    second_index = second_root / "index.html"
    first_index.write_text("first", encoding="utf-8")
    second_index.write_text("second", encoding="utf-8")
    store: dict[str, object] = {}

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)
    first = resource_resolver.register_web_resource_root(
        client_key="client.shared",
        plugin_id="plugin.first",
        root_id="assets",
        root_path=first_root,
    )
    second = resource_resolver.register_web_resource_root(
        client_key="client.shared",
        plugin_id="plugin.second",
        root_id="assets",
        root_path=second_root,
    )

    assert {root.plugin_id for root in resource_resolver.list_web_resource_roots()} == {
        "plugin.first",
        "plugin.second",
    }
    assert first.client_key == "client.shared"
    assert second.client_key == "client.shared"
    first_origin = resource_resolver.local_origin(
        plugin_id="plugin.first",
        client_key="client.shared",
        root_id="assets",
    )
    second_origin = resource_resolver.local_origin(
        plugin_id="plugin.second",
        client_key="client.shared",
        root_id="assets",
    )
    assert first_origin != second_origin
    assert (
        resource_resolver.resolve_web_source(
            client_key="client.shared",
            plugin_id="plugin.first",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value="nexus-web://assets/index.html",
            ),
        ).value
        == f"http://{first_origin}/index.html"
    )
    assert (
        resource_resolver.resolve_web_source(
            client_key="client.shared",
            plugin_id="plugin.second",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value="nexus-web://assets/index.html",
            ),
        ).value
        == f"http://{second_origin}/index.html"
    )

    resource_resolver.clear_web_resource_roots(
        plugin_id="plugin.first",
        client_key="client.shared",
        root_id="assets",
    )

    with pytest.raises(WebSessionError, match="not registered"):
        resource_resolver.resolve_web_source(
            client_key="client.shared",
            plugin_id="plugin.first",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value="nexus-web://assets/index.html",
            ),
        )
    assert (
        resource_resolver.resolve_web_source(
            client_key="client.shared",
            plugin_id="plugin.second",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value="nexus-web://assets/index.html",
            ),
        ).value
        == f"http://{second_origin}/index.html"
    )


def test_local_resource_resolution_rejects_legacy_core_scheme(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root_path = tmp_path / "web-root"
    root_path.mkdir()
    (root_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    store: dict[str, object] = {}

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)
    resource_resolver.register_web_resource_root(
        client_key="client.resources",
        plugin_id="plugin.resources",
        root_id="assets",
        root_path=root_path,
    )

    legacy_source = "nexus://assets/index.html"
    with pytest.raises(WebSessionError, match="Unsupported Web local resource scheme"):
        resource_resolver.resolve_web_source(
            client_key="client.resources",
            plugin_id="plugin.resources",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value=legacy_source,
            ),
        )


def test_local_resource_resolution_rejects_plugin_mismatch(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root_path = tmp_path / "web-root"
    root_path.mkdir()
    (root_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    store: dict[str, object] = {}

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)
    resource_resolver.register_web_resource_root(
        client_key="client.resources",
        plugin_id="plugin.resources",
        root_id="assets",
        root_path=root_path,
    )

    with pytest.raises(WebSessionError, match="not registered"):
        resource_resolver.resolve_web_source(
            client_key="client.resources",
            plugin_id="plugin.other",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value="index.html",
                resource_root_id="assets",
            ),
        )


@pytest.mark.parametrize(
    "url",
    (
        "https://10.0.0.1/",
        "https://172.16.0.1/",
        "https://192.168.1.1/",
        "https://169.254.169.254/",
        "https://[fc00::1]/",
        "https://[fe80::1]/",
    ),
)
def test_remote_page_accepts_non_public_ip_hosts(url: str) -> None:
    assert remote_page(url).url == url


@pytest.mark.parametrize(
    "url",
    (
        "https://12%37.0.0.1/",
        "https://%31%32%37.0.0.1/",
        "https://127%2e0%2e0%2e1/",
        "https://192.168.%31.1/",
        "https://169.254.169.2%35%34/",
    ),
)
def test_remote_page_accepts_percent_encoded_non_public_ip_hosts(url: str) -> None:
    assert remote_page(url).url == url


def test_remote_page_rejects_percent_encoded_bracket_host() -> None:
    with pytest.raises(WebSessionError) as exc:
        remote_page("https://[%3a%3a1]/")
    assert exc.value.code == "invalid_remote_page_url"


def test_dev_server_rejects_percent_encoded_loopback_host() -> None:
    with pytest.raises(WebSessionError) as exc:
        dev_server("http://12%37.0.0.1:8080/")
    assert exc.value.code == "dev_server_not_loopback"


def test_dev_server_rejects_percent_encoded_private_host() -> None:
    with pytest.raises(WebSessionError) as exc:
        dev_server("http://192.168.%31.1/")
    assert exc.value.code == "dev_server_not_loopback"


def test_remote_navigation_accepts_non_public_https_ip_hosts() -> None:
    assert validate_browser_navigation_url("https://192.168.1.1/") == "https://192.168.1.1/"


@pytest.mark.parametrize(
    "url",
    (
        "https://12%37.0.0.1/",
        "https://%31%32%37.0.0.1/",
        "https://192.168.%31.1/",
    ),
)
def test_remote_navigation_accepts_percent_encoded_non_public_https_ip_hosts(url: str) -> None:
    assert validate_browser_navigation_url(url) == url


def test_local_resource_roots_are_isolated_across_client_keys(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root_path = tmp_path / "web-root"
    root_path.mkdir()
    (root_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    store: dict[str, object] = {}

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)
    resource_resolver.register_web_resource_root(
        client_key="client.a",
        plugin_id="plugin.shared",
        root_id="assets",
        root_path=root_path,
    )

    # Same plugin_id but a different client_key must not reach the other client's
    # root: isolation rides on client_scope_key(plugin_id, client_key).
    with pytest.raises(WebSessionError, match="not registered"):
        resource_resolver.resolve_web_source(
            client_key="client.b",
            plugin_id="plugin.shared",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value="nexus-web://assets/index.html",
            ),
        )


def test_local_resource_resolution_rejects_symlink_escape(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    root_path = tmp_path / "web-root"
    root_path.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    secret = outside / "secret.html"
    secret.write_text("secret", encoding="utf-8")
    try:
        (root_path / "escape.html").symlink_to(secret)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("Windows symlink creation requires Developer Mode or elevated privileges.")
        raise
    store: dict[str, object] = {}

    def setdefault_for_test(*, namespace: str, name: str, factory: Callable[[], object]) -> object:
        del namespace, name, factory
        return store

    monkeypatch.setattr(resource_resolver, "_get_or_create_resource_root_state", setdefault_for_test)
    resource_resolver.register_web_resource_root(
        client_key="client.resources",
        plugin_id="plugin.resources",
        root_id="assets",
        root_path=root_path,
    )

    # A symlink inside the root that points outside it must be rejected after
    # resolution, even though the request path itself contains no "..".
    with pytest.raises(WebSessionError, match="escapes its registered root"):
        resource_resolver.resolve_web_source(
            client_key="client.resources",
            plugin_id="plugin.resources",
            source=WebSourceInfo(
                kind=WebSourceKind.LOCAL_PLUGIN,
                value="nexus-web://assets/escape.html",
            ),
        )
