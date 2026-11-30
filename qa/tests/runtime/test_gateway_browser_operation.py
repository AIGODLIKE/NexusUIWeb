from __future__ import annotations

import pytest

from nexus_web.contracts.browser import WebBrowserOperation, WebBrowserOperationKind
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.runtime.gateway import sessions


def _session() -> WebSessionInfo:
    return WebSessionInfo(
        session_id="session-main",
        plugin_id="plugin.gateway",
        client_key="client.gateway",
        helper_key="shared-helper",
        browser_state_key="plugin/plugin.gateway",
        surface_id="surface-main",
        source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="index.html"),
        status=WebSessionStatus.RUNNING,
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="running"),
        rect=WebWindowRect(x=0, y=0, width=16, height=16),
        css_viewport_size=WebViewportSize(width=16, height=16),
        pixel_size=WebBackingPixelSize(width=16, height=16),
        scale_factor=1.0,
        browser_id=1,
        document_id="document-main",
        current_url="nexus-web://plugin.gateway/index.html",
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=None,
        created_at_monotonic=1.0,
        updated_at_monotonic=1.0,
        error_code=None,
        message="running",
        window_key="main",
    )


class _RuntimeWithBrowserOperation:
    def __init__(self) -> None:
        self.calls: list[WebBrowserOperation] = []
        self.session = _session()

    def browser_operation(self, operation: WebBrowserOperation) -> WebSessionInfo:
        self.calls.append(operation)
        return self.session


class _LegacyRuntime:
    def browser_state(self, operation: object) -> WebSessionInfo:
        del operation
        return _session()


def test_browser_operation_uses_only_unified_runtime_method(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = _RuntimeWithBrowserOperation()
    operation = WebBrowserOperation(
        plugin_id="plugin.gateway",
        window_key="main",
        kind=WebBrowserOperationKind.RELOAD_IGNORE_CACHE,
    )
    monkeypatch.setattr(sessions, "runtime", lambda: runtime)

    assert sessions.browser_operation(operation) == runtime.session
    assert runtime.calls == [operation]


def test_runtime_without_unified_browser_operation_has_no_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sessions, "runtime", lambda: _LegacyRuntime())
    operation = WebBrowserOperation(
        plugin_id="plugin.gateway",
        window_key="main",
        kind=WebBrowserOperationKind.STATE,
    )

    with pytest.raises(AttributeError, match="browser_operation"):
        sessions.browser_operation(operation)


def test_gateway_no_longer_exports_six_legacy_browser_entry_points() -> None:
    for name in (
        "browser_state",
        "browser_navigate",
        "browser_back",
        "browser_forward",
        "browser_reload",
        "browser_stop",
    ):
        assert name not in sessions.__all__
        assert not hasattr(sessions, name)
