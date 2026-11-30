# pyright: reportUnusedFunction=false

from __future__ import annotations

import os
from collections.abc import Iterator
from functools import partial
from pathlib import Path

import pytest

from nexus_web.host.lifecycle import activation
from nexus_web.host.lifecycle.runtime import WebHostLifecycleResult


@pytest.fixture(autouse=True)
def _reset_activation_state() -> Iterator[None]:
    activation._activation_state.token = None
    activation._activation_state.failed_activation = False
    yield
    activation._activation_state.token = None
    activation._activation_state.failed_activation = False


def _install_activation_fakes(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[str],
    *,
    failing_install: str | None = None,
    failing_cleanup: str | None = None,
) -> object:
    event_token = object()
    session_port = object()

    def stage(name: str) -> None:
        calls.append(f"install.{name}")
        if failing_install == name:
            raise RuntimeError(f"{name} install failed")

    def cleanup(name: str) -> None:
        calls.append(f"cleanup.{name}")
        if failing_cleanup == name:
            raise RuntimeError(f"{name} cleanup failed")

    monkeypatch.setattr(activation, "install_web_host_lifecycle_hooks", lambda: stage("lifecycle"))
    monkeypatch.setattr(activation, "install_web_host_builtin_state_providers", lambda: stage("builtin"))

    def install_event() -> object:
        stage("event")
        return event_token

    def install_warmup(*, owner_id: str | None = None) -> None:
        del owner_id
        stage("warmup")

    def install_session_port(candidate: object) -> object:
        assert candidate is session_port
        stage("session_port")
        return candidate

    def stop_event(_token: activation.WebHostEventBridgeToken) -> None:
        cleanup("event_stop")

    def uninstall_event(_token: activation.WebHostEventBridgeToken) -> None:
        cleanup("event")

    def uninstall_session_port(_port: object) -> None:
        cleanup("session_port")

    def capture_no_residual(
        _token: activation.HostActivationToken,
        *,
        active_stage: str,
    ) -> None:
        del active_stage

    monkeypatch.setattr(activation, "install_web_host_event_bridge", install_event)
    monkeypatch.setattr(activation, "new_web_session_host_port", lambda: session_port)
    monkeypatch.setattr(activation, "install_web_session_host_port", install_session_port)
    monkeypatch.setattr(activation, "uninstall_web_session_host_port", uninstall_session_port)
    monkeypatch.setattr(activation, "install_web_host_runtime_warmup", install_warmup)
    monkeypatch.setattr(activation, "uninstall_web_host_runtime_warmup", lambda: cleanup("warmup"))
    monkeypatch.setattr(activation, "install_web_host_downloader_activity", lambda: stage("downloader"))
    monkeypatch.setattr(activation, "stop_web_host_downloader_activity", lambda: cleanup("downloader_stop"))
    monkeypatch.setattr(activation, "stop_web_host_event_bridge", stop_event)

    def shutdown() -> WebHostLifecycleResult:
        cleanup("shutdown")
        return WebHostLifecycleResult(reason="host_shutdown", teardown_requested=True)

    monkeypatch.setattr(activation, "shutdown_web_host", shutdown)
    monkeypatch.setattr(activation, "uninstall_web_host_event_bridge", uninstall_event)
    monkeypatch.setattr(activation, "uninstall_web_host_builtin_state_providers", lambda: cleanup("builtin"))
    monkeypatch.setattr(activation, "uninstall_web_host_lifecycle_hooks", lambda: cleanup("lifecycle"))
    monkeypatch.setattr(activation, "get_web_host_event_bridge_residual_token", lambda: None)
    monkeypatch.setattr(activation, "_capture_failed_stage_residual", capture_no_residual)
    return event_token


def test_host_activation_and_deactivation_use_fixed_stage_order(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    _install_activation_fakes(monkeypatch, calls)

    token = activation.activate_web_host(owner_id="owner.test")
    activation.deactivate_web_host(token)

    assert calls == [
        "install.lifecycle",
        "install.builtin",
        "install.event",
        "install.session_port",
        "install.warmup",
        "install.downloader",
        "cleanup.warmup",
        "cleanup.event_stop",
        "cleanup.downloader_stop",
        "cleanup.shutdown",
        "cleanup.session_port",
        "cleanup.event",
        "cleanup.builtin",
        "cleanup.lifecycle",
    ]
    assert token.cleanup_complete is True
    assert activation.get_web_host_activation_token() is None


@pytest.mark.parametrize(
    ("owner_id", "service_epoch"),
    (("", 1), ("owner.test", -1), ("owner.test", True)),
)
def test_host_activation_rejects_invalid_generation_identity(owner_id: str, service_epoch: int) -> None:
    with pytest.raises(RuntimeError, match="invalid"):
        activation.activate_web_host(owner_id=owner_id, service_epoch=service_epoch)


@pytest.mark.parametrize(
    ("failing_stage", "expected_cleanup"),
    (
        ("lifecycle", []),
        ("builtin", ["cleanup.lifecycle"]),
        ("event", ["cleanup.builtin", "cleanup.lifecycle"]),
        (
            "session_port",
            ["cleanup.event_stop", "cleanup.event", "cleanup.builtin", "cleanup.lifecycle"],
        ),
        (
            "warmup",
            [
                "cleanup.event_stop",
                "cleanup.session_port",
                "cleanup.event",
                "cleanup.builtin",
                "cleanup.lifecycle",
            ],
        ),
    ),
)
def test_host_activation_failure_rolls_back_only_owned_stages(
    monkeypatch: pytest.MonkeyPatch,
    failing_stage: str,
    expected_cleanup: list[str],
) -> None:
    calls: list[str] = []
    _install_activation_fakes(monkeypatch, calls, failing_install=failing_stage)

    with pytest.raises(RuntimeError, match=f"{failing_stage} install failed"):
        activation.activate_web_host(owner_id="owner.test")

    assert [call for call in calls if call.startswith("cleanup.")] == expected_cleanup
    assert activation.get_web_host_activation_token() is None
    assert activation.web_host_activation_failed() is False


def test_host_deactivation_keeps_failed_stage_and_continues_independent_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    _install_activation_fakes(monkeypatch, calls, failing_cleanup="shutdown")
    token = activation.activate_web_host(owner_id="owner.test")

    with pytest.raises(RuntimeError, match="shutdown cleanup failed"):
        activation.deactivate_web_host(token)

    assert calls[-7:] == [
        "cleanup.warmup",
        "cleanup.event_stop",
        "cleanup.downloader_stop",
        "cleanup.shutdown",
        "cleanup.event",
        "cleanup.builtin",
        "cleanup.lifecycle",
    ]
    assert token.host_shutdown_pending is True
    assert token.session_port_cleanup_pending is True
    assert token.warmup_cleanup_pending is False
    assert token.event_bridge_cleanup_pending is False
    assert token.builtin_state_cleanup_pending is False
    assert token.lifecycle_cleanup_pending is False

    def retry_shutdown() -> WebHostLifecycleResult:
        calls.append("cleanup.shutdown.retry")
        return WebHostLifecycleResult(reason="host_shutdown")

    monkeypatch.setattr(activation, "shutdown_web_host", retry_shutdown)
    activation.deactivate_web_host(token)

    assert calls[-2:] == ["cleanup.shutdown.retry", "cleanup.session_port"]
    assert token.cleanup_complete is True


def test_host_activation_retries_failed_deactivation_before_new_install(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    _install_activation_fakes(monkeypatch, calls, failing_cleanup="shutdown")
    first_token = activation.activate_web_host(owner_id="owner.test")

    with pytest.raises(RuntimeError, match="shutdown cleanup failed"):
        activation.deactivate_web_host(first_token)

    def retry_shutdown() -> WebHostLifecycleResult:
        calls.append("cleanup.shutdown.retry")
        return WebHostLifecycleResult(reason="host_shutdown")

    monkeypatch.setattr(activation, "shutdown_web_host", retry_shutdown)
    second_token = activation.activate_web_host(owner_id="owner.test")

    assert "cleanup.shutdown.retry" in calls
    assert second_token is not first_token
    assert second_token.activation_committed is True


def test_host_deactivation_retains_missing_event_cleanup_token() -> None:
    token = activation.HostActivationToken(
        owner_id="owner.test",
        event_bridge_cleanup_pending=True,
        activation_committed=True,
    )

    with pytest.raises(RuntimeError, match="cleanup token is unavailable"):
        activation.deactivate_web_host(token)

    assert token.event_bridge_cleanup_pending is True
    assert activation.get_web_host_activation_token() is token


def test_failed_activation_residual_is_retried_before_second_activation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    event_token = _install_activation_fakes(
        monkeypatch,
        calls,
        failing_install="warmup",
        failing_cleanup="event",
    )
    monkeypatch.setattr(activation, "get_web_host_event_bridge_residual_token", lambda: event_token)

    with pytest.raises(RuntimeError, match="warmup install failed"):
        activation.activate_web_host(owner_id="owner.test")

    assert activation.web_host_activation_failed() is True
    retained = activation.get_web_host_activation_token()
    assert retained is not None
    assert retained.event_bridge_cleanup_pending is True

    def retry_event_cleanup(_token: activation.WebHostEventBridgeToken) -> None:
        calls.append("cleanup.event.retry")

    def retry_warmup_install(*, owner_id: str | None = None) -> None:
        del owner_id
        calls.append("install.warmup.retry")

    monkeypatch.setattr(activation, "uninstall_web_host_event_bridge", retry_event_cleanup)
    monkeypatch.setattr(activation, "install_web_host_runtime_warmup", retry_warmup_install)
    token = activation.activate_web_host(owner_id="owner.test")

    assert "cleanup.event.retry" in calls
    assert calls[-2:] == ["install.warmup.retry", "install.downloader"]

    assert token.activation_committed is True


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory permissions require a Windows ACL counterpart")
@pytest.mark.parametrize("deny_delete", (False, True))
def test_host_deactivation_retries_real_state_file_cleanup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, deny_delete: bool
) -> None:
    from nexus_web.cef.helper_state import HelperStateIdentity, helper_state_path, write_helper_state
    from nexus_web.host.draw_loop import WebHostDrawLoopState
    from nexus_web.host.lifecycle import runtime as host_lifecycle
    from nexus_web.host.session_port import BlenderWebSessionHostPort
    from nexus_web.host.window.registry import WebHostAreaKey, WebWindowRegistry
    from nexus_web.identity.paths import WebDataScope, ensure_runtime_helper_data_paths_for_scope
    from nexus_web.runtime.gateway import helper as helper_gateway
    from nexus_web.runtime.manager import WebRuntime
    from nexus_web.runtime.session.host_port import (
        existing_web_session_host_port,
        install_web_session_host_port,
        uninstall_web_session_host_port,
    )
    from qa.tests.runtime.host._host_fakes import _FakeLoopBackend

    calls: list[str] = []
    _install_activation_fakes(monkeypatch, calls)
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("NEXUS_WEB_UI_CACHE_DIR", str(tmp_path / "cache"))
    port = BlenderWebSessionHostPort()
    monkeypatch.setattr(activation, "new_web_session_host_port", lambda: port)
    monkeypatch.setattr(activation, "install_web_session_host_port", install_web_session_host_port)
    monkeypatch.setattr(activation, "uninstall_web_session_host_port", uninstall_web_session_host_port)
    token = activation.activate_web_host(owner_id="nexus_web", service_epoch=1)
    runtime = WebRuntime.create()
    monkeypatch.setattr(helper_gateway, "existing_runtime_if_loaded", lambda: runtime)
    paths = ensure_runtime_helper_data_paths_for_scope(
        WebDataScope(runtime_id=runtime._runtime_id, helper_key="shared", browser_state_key="test")
    )
    helper_state = runtime._helper_pool.primary_lifecycle._state
    helper_state.helper_paths = paths
    write_helper_state(
        paths,
        HelperStateIdentity(
            runtime_id=runtime._runtime_id,
            helper_pid=12345,
            helper_process_group=None,
            host_pid=os.getpid(),
            executable=tmp_path / "helper",
        ),
    )
    state_file = helper_state_path(paths)
    lifecycle_state = host_lifecycle.WebHostLifecycleHookState()
    shutdown_calls: list[None] = []
    shutdown = partial(
        host_lifecycle.shutdown_web_host,
        registry=WebWindowRegistry(),
        loop_backend=_FakeLoopBackend(area_key=WebHostAreaKey(window_pointer=10, area_pointer=20)),
        draw_loop_state=WebHostDrawLoopState(),
        lifecycle_state=lifecycle_state,
    )

    def real_shutdown() -> WebHostLifecycleResult:
        shutdown_calls.append(None)
        return shutdown()

    monkeypatch.setattr(activation, "shutdown_web_host", real_shutdown)
    try:
        if deny_delete:
            paths.state_dir.chmod(0o500)
            with pytest.raises(RuntimeError, match="runtime teardown remains incomplete"):
                activation.deactivate_web_host(token)
            assert lifecycle_state.last_result is not None
            assert lifecycle_state.last_result.teardown_failed
            assert state_file.exists()
            assert helper_state.helper_paths is paths
            assert token.host_shutdown_pending and token.session_port_cleanup_pending
            assert not token.cleanup_complete
            assert activation.get_web_host_activation_token() is token
            assert existing_web_session_host_port() is port
            completed_stage_calls = list(calls)
            paths.state_dir.chmod(0o700)
            activation.deactivate_web_host(token)
            assert calls == completed_stage_calls
        else:
            activation.deactivate_web_host(token)
        assert lifecycle_state.last_result is not None
        assert not lifecycle_state.last_result.teardown_failed
        assert not state_file.exists()
        assert token.cleanup_complete
        assert existing_web_session_host_port() is None
        assert activation.get_web_host_activation_token() is None
        assert len(shutdown_calls) == (2 if deny_delete else 1)
        activation.deactivate_web_host(token)
        assert len(shutdown_calls) == (2 if deny_delete else 1)
    finally:
        paths.state_dir.chmod(0o700)
        if not token.cleanup_complete:
            activation.deactivate_web_host(token)
