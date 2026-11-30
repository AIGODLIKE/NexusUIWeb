from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

import nexus_web.sharing as sharing_module
from nexus_web import (
    WebErrorKind,
    WebOperationError,
    bind,
)
from nexus_web.host import (
    WebHostLifecycleResult,
)
from nexus_web.sharing import list_plugin_presence_records, process_control_table
from qa.tests.contracts._app_fixtures import (
    _assert_public_text_clean,
    _register_window_record,
    _use_web_app_state,
)
from qa.tests.contracts._contract_fixtures import _window_spec


def test_dispose_closes_only_owned_windows_and_is_idempotent(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.dispose",
        client_key="client.dispose",
        window_key="owned",
    )
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.dispose",
        client_key="client.foreign",
        window_key="foreign",
    )
    calls: list[tuple[str, str, str]] = []

    def close_window(*, plugin_id: str, window_key: str, reason: str = "window_close") -> WebHostLifecycleResult:
        calls.append((plugin_id, window_key, reason))
        return WebHostLifecycleResult(reason=reason)

    monkeypatch.setattr("nexus_web.windowing.close_window", close_window)
    monkeypatch.setattr("nexus_web.windowing._close_window_local", close_window)
    plugin = bind("plugin.app.dispose", client_key="client.dispose")

    plugin.dispose()
    plugin.dispose()

    assert calls == [("plugin.app.dispose", "owned", "plugin_dispose")]
    assert plugin.disposed is True


def test_dispose_retains_client_lease_until_owned_window_cleanup_retries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.dispose.failure",
        client_key="client.dispose.failure",
        window_key="owned",
    )

    fail_close = True

    def close_window(*, plugin_id: str, window_key: str, reason: str = "window_close") -> WebHostLifecycleResult:
        assert (plugin_id, window_key, reason) == (
            "plugin.app.dispose.failure",
            "owned",
            "plugin_dispose",
        )
        if fail_close:
            return WebHostLifecycleResult(reason=reason, failed_session_ids=("session-failed",))
        return WebHostLifecycleResult(reason=reason)

    monkeypatch.setattr("nexus_web.windowing.close_window", close_window)
    monkeypatch.setattr("nexus_web.windowing._close_window_local", close_window)
    plugin = bind("plugin.app.dispose.failure", client_key="client.dispose.failure")
    plugin.bridge()
    assert any(record.client_key == "client.dispose.failure" for record in list_plugin_presence_records())

    with pytest.raises(WebOperationError, match="Nexus Web helper failed to complete the operation.") as exc:
        plugin.dispose()

    assert exc.value.kind is WebErrorKind.HELPER_FAILED
    _assert_public_text_clean(str(exc.value))
    assert plugin.disposed is False
    assert any(record.client_key == "client.dispose.failure" for record in list_plugin_presence_records())
    rebound = bind("plugin.app.dispose.failure", client_key="client.dispose.failure")
    assert rebound is plugin
    fail_close = False
    plugin.dispose()
    assert plugin.disposed is True
    assert not any(record.client_key == "client.dispose.failure" for record in list_plugin_presence_records())


def test_dispose_retains_retry_ownership_when_lease_release_fails(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.dispose.release_failure")
    original_release = sharing_module.release_client_lease
    release_should_fail = True

    def release_client_lease(
        *,
        scope_key: str,
        client_instance_id: str,
        allow_claiming: bool = False,
    ) -> str:
        if release_should_fail:
            raise RuntimeError("Synthetic client lease release failure.")
        return original_release(
            scope_key=scope_key,
            client_instance_id=client_instance_id,
            allow_claiming=allow_claiming,
        )

    monkeypatch.setattr(sharing_module, "release_client_lease", release_client_lease)

    with pytest.raises(WebOperationError, match="Nexus Web operation failed") as exc:
        plugin.dispose()

    assert exc.value.kind is WebErrorKind.INTERNAL_ERROR
    assert plugin.disposed is False
    lease = next(
        lease
        for lease in sharing_module.list_client_leases()
        if lease.plugin_id == "plugin.app.dispose.release_failure"
    )
    assert lease.state == "dispose_failed"

    release_should_fail = False
    plugin.dispose()
    assert plugin.disposed is True
    assert sharing_module.get_client_lease(lease.scope_key) is None


def test_dispose_accepts_lease_release_that_already_committed(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.dispose.release_committed")
    original_release = sharing_module.release_client_lease

    def release_client_lease(
        *,
        scope_key: str,
        client_instance_id: str,
        allow_claiming: bool = False,
    ) -> str:
        assert (
            original_release(
                scope_key=scope_key,
                client_instance_id=client_instance_id,
                allow_claiming=allow_claiming,
            )
            == "released"
        )
        return original_release(
            scope_key=scope_key,
            client_instance_id=client_instance_id,
            allow_claiming=allow_claiming,
        )

    monkeypatch.setattr(sharing_module, "release_client_lease", release_client_lease)

    plugin.dispose()

    assert plugin.disposed is True
    rebound = bind("plugin.app.dispose.release_committed")
    assert rebound is not plugin
    rebound.dispose()


def test_dispose_does_not_touch_replacement_lease_after_cleanup(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin_id = "plugin.app.dispose.replacement_lease"
    plugin = bind(plugin_id)
    original_release = sharing_module.release_client_lease
    owned_lease = next(lease for lease in sharing_module.list_client_leases() if lease.plugin_id == plugin_id)
    replacement_instance_id = "web_client_replacement_generation"

    def release_client_lease(
        *,
        scope_key: str,
        client_instance_id: str,
        allow_claiming: bool = False,
    ) -> str:
        lease_table = cast(dict[str, object], process_control_table()["client_leases_v1"])
        record = cast(dict[str, object], lease_table[scope_key])
        record["client_instance_id"] = replacement_instance_id
        return original_release(
            scope_key=scope_key,
            client_instance_id=client_instance_id,
            allow_claiming=allow_claiming,
        )

    monkeypatch.setattr(sharing_module, "release_client_lease", release_client_lease)

    with pytest.raises(WebOperationError, match="Nexus Web operation failed") as exc:
        plugin.dispose()

    assert exc.value.kind is WebErrorKind.INTERNAL_ERROR
    assert plugin.disposed is True
    plugin.dispose()
    replacement = sharing_module.get_client_lease(owned_lease.scope_key)
    assert replacement is not None
    assert replacement.client_instance_id == replacement_instance_id


def test_disposed_plugin_rejects_lifecycle_operations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.disposed", root=tmp_path)
    plugin.dispose()
    spec = _window_spec("index.html")

    opened = plugin.open_window("main", spec)
    closed = plugin.close_window("main")

    assert opened.ok is False
    assert opened.error is WebErrorKind.NOT_FOUND
    assert closed.ok is False
    assert closed.error is WebErrorKind.NOT_FOUND
    with pytest.raises(WebOperationError, match="disposed") as browser_error:
        plugin.browser("main").state()
    assert browser_error.value.kind is WebErrorKind.NOT_FOUND
    with pytest.raises(WebOperationError, match="disposed") as bridge_error:
        plugin.bridge()
    assert bridge_error.value.kind is WebErrorKind.NOT_FOUND


def test_dispose_allows_rebinding_same_plugin_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    root = tmp_path / "addon"
    root.mkdir()
    first = bind("plugin.app.rebind", root=root)

    first.dispose()
    second = bind("plugin.app.rebind", root=root)

    assert second is not first
    assert second.disposed is False
    second.dispose()
