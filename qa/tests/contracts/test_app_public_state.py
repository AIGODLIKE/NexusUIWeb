from __future__ import annotations

from pathlib import Path

import pytest

import nexus_web
from nexus_web import (
    WebErrorKind,
    bind,
)
from nexus_web.contracts.availability import WebRuntimeAvailability, WebRuntimeAvailabilityStatus
from nexus_web.contracts.browser import WebBrowserOperation, WebBrowserOperationKind
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.host import (
    plan_web_window_session,
)
from qa.tests.contracts._app_fixtures import (
    _assert_public_text_clean,
    _register_window_record,
    _session_from_request,
    _use_web_app_state,
)
from qa.tests.contracts._contract_fixtures import _window_spec


def test_public_browser_state_sanitizes_internal_session_details(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.browser_sanitize",
        client_key="client.browser_sanitize",
        window_key="main",
    )
    plan = plan_web_window_session(
        plugin_id="plugin.app.browser_sanitize",
        client_key="client.browser_sanitize",
        window_key="main",
        spec=_window_spec("main.html"),
        default_root=tmp_path,
    )
    session = _session_from_request(
        plan.session_request,
        status=WebSessionStatus.ERROR,
        error_code=WebSessionErrorCode.HELPER_CLOSED,
        message="session_id=session-main surface-main slot 1 failed at /tmp/native/libbridge.dylib\nTraceback...",
    )

    def dispatch_web_host_browser_operation(operation: WebBrowserOperation) -> WebSessionInfo:
        assert operation == WebBrowserOperation(
            plugin_id="plugin.app.browser_sanitize",
            window_key="main",
            kind=WebBrowserOperationKind.STATE,
        )
        return session

    monkeypatch.setattr(
        "nexus_web.host.window.browser.dispatch_web_host_browser_operation",
        dispatch_web_host_browser_operation,
    )
    plugin = bind("plugin.app.browser_sanitize", client_key="client.browser_sanitize")

    result = plugin.browser("main").state()

    assert result.error is WebErrorKind.HELPER_FAILED
    assert result.message == "Nexus Web helper failed to complete the operation."
    _assert_public_text_clean(result.message)
    plugin.dispose()


def test_public_browser_state_sanitizes_internal_opening_progress(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.progress_sanitize",
        client_key="client.progress_sanitize",
        window_key="main",
    )
    plan = plan_web_window_session(
        plugin_id="plugin.app.progress_sanitize",
        client_key="client.progress_sanitize",
        window_key="main",
        spec=_window_spec("main.html"),
        default_root=tmp_path,
    )
    session = _session_from_request(
        plan.session_request,
        status=WebSessionStatus.WAITING_CREATE_ACK,
        message="Nexus UI Web helper create_surface request is waiting for ack.",
    )

    def dispatch_web_host_browser_operation(operation: WebBrowserOperation) -> WebSessionInfo:
        assert operation == WebBrowserOperation(
            plugin_id="plugin.app.progress_sanitize",
            window_key="main",
            kind=WebBrowserOperationKind.STATE,
        )
        return session

    monkeypatch.setattr(
        "nexus_web.host.window.browser.dispatch_web_host_browser_operation",
        dispatch_web_host_browser_operation,
    )
    plugin = bind("plugin.app.progress_sanitize", client_key="client.progress_sanitize")

    result = plugin.browser("main").state()

    assert result.status == "opening"
    assert result.error is None
    assert result.message == "Web window is opening."
    _assert_public_text_clean(result.message)
    plugin.dispose()


def test_public_browser_state_uses_status_fallback_for_blank_internal_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.blank_message",
        client_key="client.blank_message",
        window_key="main",
    )
    plan = plan_web_window_session(
        plugin_id="plugin.app.blank_message",
        client_key="client.blank_message",
        window_key="main",
        spec=_window_spec("main.html"),
        default_root=tmp_path,
    )
    session = _session_from_request(
        plan.session_request,
        status=WebSessionStatus.RUNNING,
        message="   ",
    )

    def dispatch_web_host_browser_operation(operation: WebBrowserOperation) -> WebSessionInfo:
        assert operation == WebBrowserOperation(
            plugin_id="plugin.app.blank_message",
            window_key="main",
            kind=WebBrowserOperationKind.STATE,
        )
        return session

    monkeypatch.setattr(
        "nexus_web.host.window.browser.dispatch_web_host_browser_operation",
        dispatch_web_host_browser_operation,
    )
    plugin = bind("plugin.app.blank_message", client_key="client.blank_message")

    result = plugin.browser("main").state()

    assert result.status == "running"
    assert result.message == "Web window is running."
    plugin.dispose()


def test_public_runtime_status_sanitizes_internal_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    def probe_web_runtime_availability() -> WebRuntimeAvailability:
        return WebRuntimeAvailability(
            available=False,
            status=WebRuntimeAvailabilityStatus.NATIVE_BRIDGE_UNAVAILABLE,
            reason="native bridge failed at /tmp/native/libbridge.dylib for session-main",
        )

    monkeypatch.setattr("nexus_web.availability.probe_web_runtime_availability", probe_web_runtime_availability)

    result = nexus_web.probe_web_runtime_availability()

    assert result.status == "unavailable"
    assert result.reason == "Nexus UI Web runtime is unavailable."
    _assert_public_text_clean(result.reason)
