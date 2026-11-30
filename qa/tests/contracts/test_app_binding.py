from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import NoReturn

import pytest

import nexus_web.app as app_module
import nexus_web.runtime as runtime_module
import nexus_web.runtime.gateway as runtime_gateway_module
import nexus_web.sharing as sharing_module
from nexus_web import (
    WebErrorKind,
    WebOperationError,
    bind,
)
from qa.tests._paths import REPO_ROOT
from qa.tests.contracts._app_fixtures import _use_web_app_state


def test_public_bind_and_web_import_without_runtime_side_effects() -> None:
    code = """
import sys
from nexus_web import bind, web

forbidden = [
    "ctypes",
    "nexus_web.backend",
    "nexus_web.identity.paths",
    "nexus_web.cef.version_config",
    "nexus_web.host",
    "nexus_web.runtime.manager",
    "nexus_web.contracts.dynlib",
    "nexus_web.native.bridge",
    "nexus_web.cef.commands",
    "nexus_web.cef.launcher",
    "nexus_web.native.loader",
]
loaded = [name for name in forbidden if name in sys.modules]
assert not loaded, loaded
assert callable(bind)
assert callable(web.local_app)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_availability_import_without_runtime_side_effects() -> None:
    code = """
import sys
import nexus_web.availability

forbidden = [
    "ctypes",
    "nexus_web.backend",
    "nexus_web.identity.paths",
    "nexus_web.cef.version_config",
    "nexus_web.contracts.dynlib",
    "nexus_web.native.bridge",
    "nexus_web.native.loader",
    "nexus_web.runtime.manager",
]
loaded = [name for name in forbidden if name in sys.modules]
assert not loaded, loaded
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr


def test_runtime_all_matches_lazy_public_exports() -> None:
    expected_exports = (
        runtime_module._MANAGER_EXPORTS
        | runtime_module._GATEWAY_EXPORTS
        | runtime_module._POLICY_EXPORTS
        | runtime_module._RESOURCE_RESOLVER_EXPORTS
    )

    assert set(runtime_module.__all__) == expected_exports
    assert len(runtime_module.__all__) == len(expected_exports)


def test_runtime_gateway_lazy_exports_resolve() -> None:
    for name in runtime_gateway_module.__all__:
        assert name in runtime_module._GATEWAY_EXPORTS
        assert getattr(runtime_module, name) is getattr(runtime_gateway_module, name)


def test_bind_reuses_same_plugin_client_and_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    root = tmp_path / "addon"
    root.mkdir()

    first = bind("plugin.app", root=root)
    second = bind("plugin.app", root=root)

    assert second is first
    assert first.plugin_id == "plugin.app"
    assert first.client_key == "plugin.app"
    assert first.root == root.resolve(strict=False)
    first.dispose()


def test_bind_notifies_downloader_only_after_client_becomes_active(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    observed: list[tuple[str, str]] = []

    def notify() -> None:
        lease = next(item for item in sharing_module.list_client_leases() if item.plugin_id == "plugin.app.notify")
        assert lease.state == "active"
        assert (lease.plugin_id, lease.client_key) in app_module._ACTIVE_APPS
        observed.append((lease.client_instance_id, lease.state))

    monkeypatch.setattr("nexus_web.host.lifecycle.activation.notify_web_host_downloader_client_bound", notify)

    plugin = bind("plugin.app.notify")

    assert len(observed) == 1
    assert observed[0][1] == "active"
    plugin.dispose()


def test_bind_remains_successful_when_downloader_notification_fails(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)

    def fail_notify() -> NoReturn:
        raise RuntimeError("Synthetic downloader notification failure.")

    monkeypatch.setattr("nexus_web.host.lifecycle.activation.notify_web_host_downloader_client_bound", fail_notify)

    plugin = bind("plugin.app.notify_failure")

    assert plugin.disposed is False
    plugin.dispose()


def test_bind_rejects_same_client_with_different_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    plugin = bind("plugin.app.root", root=first_root)

    with pytest.raises(WebOperationError, match="different root") as exc:
        bind("plugin.app.root", root=second_root)
    assert exc.value.kind is WebErrorKind.ALREADY_EXISTS

    plugin.dispose()


@pytest.mark.parametrize(
    ("plugin_id", "client_key", "match"),
    (
        ("", None, "plugin_id must be non-empty"),
        ("plugin.app.invalid_client", "", "client_key must be non-empty"),
    ),
)
def test_bind_rejects_invalid_identity_with_public_error(
    plugin_id: str,
    client_key: str | None,
    match: str,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)

    with pytest.raises(WebOperationError, match=match) as exc:
        bind(plugin_id, client_key=client_key)

    assert exc.value.kind is WebErrorKind.INVALID_INPUT


def test_failed_bind_lease_release_remains_retryable_across_repeated_failures(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin_id = "plugin.app.bind.release_failure"
    original_create_context = app_module.create_client_context
    original_release = sharing_module.release_client_lease
    release_failures = 2

    def fail_create_context(**_kwargs: object) -> NoReturn:
        raise RuntimeError("Synthetic bind context failure.")

    def release_client_lease(
        *,
        scope_key: str,
        client_instance_id: str,
        allow_claiming: bool = False,
    ) -> str:
        nonlocal release_failures
        if release_failures:
            release_failures -= 1
            raise RuntimeError("Synthetic bind lease release failure.")
        return original_release(
            scope_key=scope_key,
            client_instance_id=client_instance_id,
            allow_claiming=allow_claiming,
        )

    monkeypatch.setattr(app_module, "create_client_context", fail_create_context)
    monkeypatch.setattr(sharing_module, "release_client_lease", release_client_lease)

    with pytest.raises(WebOperationError, match="Nexus Web operation failed") as exc:
        bind(plugin_id)

    assert exc.value.kind is WebErrorKind.INTERNAL_ERROR
    cause = exc.value.__cause__
    assert isinstance(cause, RuntimeError)
    assert str(cause) == "Synthetic bind context failure."
    assert any("lease release failed" in note for note in getattr(cause, "__notes__", ()))
    lease = next(lease for lease in sharing_module.list_client_leases() if lease.plugin_id == plugin_id)
    assert lease.state == "dispose_failed"
    assert lease.client_instance_id in app_module._FAILED_BIND_CLEANUPS

    with pytest.raises(RuntimeError, match="Synthetic bind lease release failure"):
        app_module.dispose_local_clients_for_provider(client_instance_id=lease.client_instance_id)

    retained = sharing_module.get_client_lease(lease.scope_key)
    assert retained is not None
    assert retained.state == "dispose_failed"
    assert lease.client_instance_id in app_module._FAILED_BIND_CLEANUPS

    app_module.dispose_local_clients_for_provider(client_instance_id=lease.client_instance_id)
    assert sharing_module.get_client_lease(lease.scope_key) is None
    assert lease.client_instance_id not in app_module._FAILED_BIND_CLEANUPS

    monkeypatch.setattr(app_module, "create_client_context", original_create_context)
    plugin = bind(plugin_id)
    plugin.dispose()


def test_dispose_after_reclaimed_lease_finalizes_and_allows_rebind(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.reclaim")
    lease = next(item for item in sharing_module.list_client_leases() if item.plugin_id == "plugin.app.reclaim")

    assert sharing_module.evict_client_lease(scope_key=lease.scope_key) == "evicted"

    plugin.dispose()

    assert plugin.disposed is True
    assert ("plugin.app.reclaim", "plugin.app.reclaim") not in app_module._ACTIVE_APPS
    rebound = bind("plugin.app.reclaim")
    assert rebound is not plugin
    rebound.dispose()


def test_register_provider_delegates_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    import nexus_web

    calls: list[str] = []

    def ensure_reporter() -> bool:
        calls.append("reporter")
        return False

    monkeypatch.setattr("nexus_web.error_reporter.ensure_web_exception_reporter", ensure_reporter)
    monkeypatch.setattr("nexus_web.provider.register_deferred", lambda: calls.append("register"))

    def _defer(callback: Callable[[], None]) -> None:
        calls.append("defer")

    monkeypatch.setattr("nexus_web.provider.defer_until_converged", _defer)

    nexus_web.register_provider()
    nexus_web.register_provider()

    assert calls == ["reporter", "register", "defer", "reporter", "register", "defer"]


def test_register_provider_rolls_back_new_reporter_without_provider_residual(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import nexus_web

    calls: list[str] = []
    monkeypatch.setattr("nexus_web.error_reporter.ensure_web_exception_reporter", lambda: True)
    monkeypatch.setattr("nexus_web.error_reporter.uninstall_web_exception_reporter", lambda: calls.append("uninstall"))
    monkeypatch.setattr("nexus_web.provider.has_registration_residual", lambda: False)

    def fail_register() -> None:
        raise RuntimeError("register failed")

    monkeypatch.setattr("nexus_web.provider.register_deferred", fail_register)

    with pytest.raises(RuntimeError, match="register failed"):
        nexus_web.register_provider()

    assert calls == ["uninstall"]


def test_register_provider_preserves_reporter_with_provider_residual(monkeypatch: pytest.MonkeyPatch) -> None:
    import nexus_web

    calls: list[str] = []
    monkeypatch.setattr("nexus_web.error_reporter.ensure_web_exception_reporter", lambda: True)
    monkeypatch.setattr("nexus_web.error_reporter.uninstall_web_exception_reporter", lambda: calls.append("uninstall"))
    monkeypatch.setattr("nexus_web.provider.has_registration_residual", lambda: True)

    def fail_register() -> None:
        raise RuntimeError("register failed")

    monkeypatch.setattr("nexus_web.provider.register_deferred", fail_register)

    with pytest.raises(RuntimeError, match="register failed"):
        nexus_web.register_provider()

    assert calls == []


def test_unregister_provider_delegates_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    import nexus_web

    calls: list[str] = []
    monkeypatch.setattr("nexus_web.provider.cancel_deferred_start", lambda: calls.append("cancel"))
    monkeypatch.setattr("nexus_web.provider.unregister", lambda: calls.append("unregister"))
    monkeypatch.setattr("nexus_web.error_reporter.uninstall_web_exception_reporter", lambda: calls.append("reporter"))

    nexus_web.unregister_provider()

    assert calls == ["cancel", "unregister", "reporter"]


def test_unregister_provider_preserves_reporter_when_provider_withdrawal_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import nexus_web

    calls: list[str] = []
    monkeypatch.setattr("nexus_web.provider.cancel_deferred_start", lambda: calls.append("cancel"))

    def fail_unregister() -> None:
        calls.append("unregister")
        raise RuntimeError("unregister failed")

    monkeypatch.setattr("nexus_web.provider.unregister", fail_unregister)
    monkeypatch.setattr("nexus_web.error_reporter.uninstall_web_exception_reporter", lambda: calls.append("reporter"))

    with pytest.raises(RuntimeError, match="unregister failed"):
        nexus_web.unregister_provider()

    assert calls == ["cancel", "unregister"]


def test_unregistered_provider_error_guides_registration() -> None:
    from nexus_web._public_conversion import raise_web_operation_error
    from nexus_web.contracts.errors import PROVIDER_CANDIDATE_NOT_REGISTERED_MESSAGE

    with pytest.raises(WebOperationError) as excinfo:
        raise_web_operation_error(RuntimeError(PROVIDER_CANDIDATE_NOT_REGISTERED_MESSAGE))

    assert excinfo.value.kind is WebErrorKind.INTERNAL_ERROR
    assert "register_provider" in (excinfo.value.hint or "")
