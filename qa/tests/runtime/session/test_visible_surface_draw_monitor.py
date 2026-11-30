from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Literal, cast

import pytest

from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.contracts.session import (
    WebFrameDrawResult,
    WebSessionInfo,
    WebSessionStatus,
    WebSlotInfo,
    WebSlotStatus,
)
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.contracts.window import (
    WebBackingPixelSize,
    WebViewportSize,
    WebWindowRect,
)
from nexus_web.native.abi import NativeTeardownStatus
from nexus_web.native.bridge_contract import (
    RouteAImportStatus,
    RouteAReceiveStatus,
    RouteAStatus,
    WindowsImportStatus,
)
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.surface import draw_monitor as draw_monitor_module
from nexus_web.runtime.session.surface.draw_monitor import (
    VisibleSurfaceDrawMonitor,
    VisibleSurfaceLifecyclePort,
)
from nexus_web.runtime.session.surface.native_bridge import SurfaceBridgeCoordinator, WebSessionDrawResult
from qa.tests.runtime._runtime_fixtures import _draw_result
from qa.tests.runtime._runtime_test_state import reset_lifecycle_state
from qa.tests.runtime.session.test_visible_surface_lifecycle import _FakeBridge, _LifecycleHarness


def _session(
    session_id: str = "ses_main",
    *,
    status: WebSessionStatus = WebSessionStatus.WAITING_FIRST_FRAME,
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id="plugin.test",
        client_key="client.test",
        helper_key="shared",
        browser_state_key="plugin/plugin.test",
        surface_id=f"surface-{session_id}",
        source=WebSourceInfo(kind=WebSourceKind.REMOTE_URL, value="https://example.test/"),
        status=status,
        slot=WebSlotInfo(slot_id=3, status=WebSlotStatus.RUNNING, message="slot running"),
        rect=WebWindowRect(x=1, y=2, width=100, height=80),
        css_viewport_size=WebViewportSize(width=100, height=80),
        pixel_size=WebBackingPixelSize(width=100, height=80),
        scale_factor=1.0,
        browser_id=None,
        document_id=f"doc-{session_id}",
        current_url="https://example.test/",
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=True,
        hidden=False,
        debug_name=None,
        created_at_monotonic=1.0,
        updated_at_monotonic=1.0,
        error_code=None,
        message="waiting for first frame",
        window_key="main",
    )


def _failure(
    *,
    status: int = int(RouteAStatus.FIRST_FRAME_PENDING),
    receive_status: int = int(RouteAReceiveStatus.FIRST_FRAME_PENDING),
    message: str = "waiting_for_first",
    import_status: int = 0,
) -> WebFrameDrawResult:
    base: WebFrameDrawResult = _draw_result()
    return replace(
        base,
        ok=False,
        status=status,
        receive_status=receive_status,
        import_status=import_status,
        message=message,
    )


class _FakeSurfaceBridge:
    def __init__(self, results: dict[str, WebFrameDrawResult]) -> None:
        self.results = results
        self.draw_session_ids: tuple[str, ...] = ()

    def draw_visible_session_results(
        self,
        *,
        store: WebSessionStore,
        session_ids: tuple[str, ...],
        web_root: Path,
        display_refresh_hz: float | None = None,
    ) -> tuple[WebSessionDrawResult, ...]:
        del store, web_root, display_refresh_hz
        self.draw_session_ids = session_ids
        return tuple(WebSessionDrawResult(session_id, self.results[session_id]) for session_id in session_ids)


class _FakeLifecycle:
    def __init__(
        self,
        *,
        visible_ids: tuple[str, ...],
        sessions: tuple[WebSessionInfo, ...],
        waiting_since: float | None = 1.0,
    ) -> None:
        self.visible_ids = visible_ids
        self.sessions = {session.session_id: session for session in sessions}
        self.waiting_since = waiting_since
        self.errors: list[tuple[str, WebSessionErrorCode, str]] = []
        self.rebuilds: list[tuple[str, str]] = []
        self.stale_messages: list[str] = []
        self.rebuild_result: WebSessionInfo | None = None

    def prepare_visible_draw_ids(self, session_ids: tuple[str, ...] | None) -> tuple[str, ...]:
        if session_ids is None:
            return self.visible_ids
        visible = set(self.visible_ids)
        return tuple(session_id for session_id in session_ids if session_id in visible)

    def visible_session_ids(self) -> tuple[str, ...]:
        return self.visible_ids

    def session_by_id(self, session_id: str) -> WebSessionInfo | None:
        return self.sessions.get(session_id)

    def first_frame_wait_started(self, session_id: str) -> float | None:
        del session_id
        return self.waiting_since

    def mark_visible_session_error(
        self,
        session_id: str,
        *,
        code: WebSessionErrorCode,
        message: str,
    ) -> WebSessionInfo:
        self.errors.append((session_id, code, message))
        return self.sessions[session_id]

    def mark_stale_bridge_visible_sessions(self, *, message: str) -> NativeTeardownStatus:
        self.stale_messages.append(message)
        return NativeTeardownStatus.COMPLETE

    def rebuild_visible_surface(
        self,
        session: WebSessionInfo,
        *,
        web_root: Path,
        reason: str,
    ) -> WebSessionInfo:
        del web_root
        self.rebuilds.append((session.session_id, reason))
        if self.rebuild_result is not None:
            return self.rebuild_result
        return session


def _monitor(
    bridge: _FakeSurfaceBridge,
    lifecycle: _FakeLifecycle,
) -> VisibleSurfaceDrawMonitor:
    return VisibleSurfaceDrawMonitor(
        session_store=cast(WebSessionStore, object()),
        surface_bridge=cast(SurfaceBridgeCoordinator, bridge),
        lifecycle=cast(VisibleSurfaceLifecyclePort, lifecycle),
    )


def test_draw_monitor_filters_requested_sessions_and_preserves_order(tmp_path: Path) -> None:
    first = _session("ses_first", status=WebSessionStatus.RUNNING)
    second = _session("ses_second", status=WebSessionStatus.RUNNING)
    bridge = _FakeSurfaceBridge({"ses_first": _draw_result(), "ses_second": _draw_result()})
    recovery = _FakeLifecycle(visible_ids=("ses_first", "ses_second"), sessions=(first, second))

    results = _monitor(bridge, recovery).draw_visible_sessions(
        web_root=tmp_path,
        session_ids=("ses_missing", "ses_second", "ses_first"),
    )

    assert bridge.draw_session_ids == ("ses_second", "ses_first")
    assert len(results) == 2


@pytest.mark.parametrize("windows_copy_pending", [False, True])
def test_first_frame_failure_before_watchdog_deadline_does_not_rebuild(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    windows_copy_pending: bool,
) -> None:
    monkeypatch.setattr(draw_monitor_module.time, "monotonic", lambda: 10.0)
    session = _session()
    failure = (
        _failure(
            status=int(WindowsImportStatus.GPU_COPY_PENDING),
            receive_status=0,
            import_status=int(WindowsImportStatus.GPU_COPY_PENDING),
            message="windows CEF GPU copy pending; drew cached GPU texture",
        )
        if windows_copy_pending
        else _failure()
    )
    bridge = _FakeSurfaceBridge({session.session_id: failure})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,), waiting_since=5.0)

    _monitor(bridge, recovery).draw_visible_sessions(web_root=tmp_path)

    assert recovery.rebuilds == []
    assert recovery.errors == []
    assert recovery.stale_messages == []


@pytest.mark.parametrize("windows_copy_pending", [False, True])
def test_first_frame_watchdog_rebuilds_once_then_marks_timeout(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    windows_copy_pending: bool,
) -> None:
    monkeypatch.setattr(draw_monitor_module.time, "monotonic", lambda: 10.0)
    session = _session()
    failure = (
        _failure(
            status=int(WindowsImportStatus.GPU_COPY_PENDING),
            receive_status=0,
            import_status=int(WindowsImportStatus.GPU_COPY_PENDING),
            message="still waiting",
        )
        if windows_copy_pending
        else _failure(message="still waiting")
    )
    bridge = _FakeSurfaceBridge({session.session_id: failure})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,), waiting_since=1.0)
    monitor = _monitor(bridge, recovery)

    monitor.draw_visible_sessions(web_root=tmp_path)
    monitor.draw_visible_sessions(web_root=tmp_path)

    assert recovery.rebuilds == [(session.session_id, "still waiting")]
    assert recovery.errors == [(session.session_id, WebSessionErrorCode.FIRST_FRAME_TIMEOUT, "still waiting")]
    assert recovery.stale_messages == []


def test_terminal_first_frame_failure_marks_error_without_rebuild(tmp_path: Path) -> None:
    session = _session()
    result = _failure(
        receive_status=int(RouteAReceiveStatus.GPU_IMPORT_FAILED),
        message="gpu import failed",
        import_status=1,
    )
    bridge = _FakeSurfaceBridge({session.session_id: result})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,))

    _monitor(bridge, recovery).draw_visible_sessions(web_root=tmp_path)

    assert recovery.rebuilds == []
    assert recovery.errors == [(session.session_id, WebSessionErrorCode.GPU_IMPORT_FAILED, "gpu import failed")]


def test_first_frame_consumed_source_token_failure_rebuilds_surface(tmp_path: Path) -> None:
    session = _session()
    result = _failure(
        receive_status=int(RouteAReceiveStatus.GPU_IMPORT_FAILED),
        import_status=int(WindowsImportStatus.SOURCE_TOKEN_TERMINAL),
        message="surface rebuild required",
    )
    bridge = _FakeSurfaceBridge({session.session_id: result})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,))

    _monitor(bridge, recovery).draw_visible_sessions(web_root=tmp_path)

    assert recovery.errors == []
    assert recovery.rebuilds == [(session.session_id, "surface rebuild required")]


@pytest.mark.parametrize(
    ("import_status", "message"),
    (
        (
            RouteAImportStatus.WRAPPED_TEXTURE_SENTINEL_CORRUPTED,
            "slot_wrapped_texture_sentinel_corrupted",
        ),
        (
            RouteAImportStatus.WRAPPED_TEXTURE_HANDLE_MISMATCH,
            "slot_wrapped_texture_handle_mismatch",
        ),
    ),
)
def test_running_wrapped_texture_terminal_import_marks_error(
    import_status: RouteAImportStatus,
    message: str,
    tmp_path: Path,
) -> None:
    session = _session(status=WebSessionStatus.RUNNING)
    result = _failure(
        receive_status=int(RouteAReceiveStatus.GPU_IMPORT_FAILED),
        import_status=int(import_status),
        message=message,
    )
    bridge = _FakeSurfaceBridge({session.session_id: result})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,))

    _monitor(bridge, recovery).draw_visible_sessions(web_root=tmp_path)

    assert recovery.errors == [
        (
            session.session_id,
            WebSessionErrorCode.GPU_IMPORT_FAILED,
            message,
        )
    ]
    assert recovery.rebuilds == []


def test_running_generic_import_failure_stays_diagnostic_only(tmp_path: Path) -> None:
    session = _session(status=WebSessionStatus.RUNNING)
    result = _failure(
        receive_status=int(RouteAReceiveStatus.GPU_IMPORT_FAILED),
        import_status=int(RouteAImportStatus.NULL_IOSURFACE),
        message="gpu import failed",
    )
    bridge = _FakeSurfaceBridge({session.session_id: result})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,))

    _monitor(bridge, recovery).draw_visible_sessions(web_root=tmp_path)

    assert recovery.errors == []
    assert recovery.rebuilds == []


def test_running_consumed_source_token_failure_rebuilds_surface(tmp_path: Path) -> None:
    session = _session(status=WebSessionStatus.RUNNING)
    result = _failure(
        receive_status=int(RouteAReceiveStatus.GPU_IMPORT_FAILED),
        import_status=int(WindowsImportStatus.SOURCE_TOKEN_TERMINAL),
        message="surface rebuild required",
    )
    bridge = _FakeSurfaceBridge({session.session_id: result})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,))

    _monitor(bridge, recovery).draw_visible_sessions(web_root=tmp_path)

    assert recovery.errors == []
    assert recovery.rebuilds == [(session.session_id, "surface rebuild required")]


def test_consumed_source_token_failure_is_bounded_to_one_rebuild(tmp_path: Path) -> None:
    session = _session(status=WebSessionStatus.RUNNING)
    result = _failure(
        receive_status=int(RouteAReceiveStatus.GPU_IMPORT_FAILED),
        import_status=int(WindowsImportStatus.SOURCE_TOKEN_TERMINAL),
        message="surface rebuild required",
    )
    bridge = _FakeSurfaceBridge({session.session_id: result})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,))
    monitor = _monitor(bridge, recovery)

    monitor.draw_visible_sessions(web_root=tmp_path)
    monitor.draw_visible_sessions(web_root=tmp_path)

    assert recovery.rebuilds == [(session.session_id, "surface rebuild required")]
    assert recovery.errors == [(session.session_id, WebSessionErrorCode.GPU_IMPORT_FAILED, "surface rebuild required")]


def test_stale_bridge_failure_marks_all_visible_sessions_and_stops_processing(tmp_path: Path) -> None:
    first = _session("ses_first")
    second = _session("ses_second")
    stale = _failure(
        status=int(RouteAStatus.STALE_BRIDGE_SYMBOLS),
        receive_status=0,
        message="stale symbols",
    )
    terminal = _failure(receive_status=int(RouteAReceiveStatus.GPU_IMPORT_FAILED), message="gpu import failed")
    bridge = _FakeSurfaceBridge({"ses_first": stale, "ses_second": terminal})
    recovery = _FakeLifecycle(visible_ids=("ses_first", "ses_second"), sessions=(first, second))

    _monitor(bridge, recovery).draw_visible_sessions(web_root=tmp_path)

    assert recovery.stale_messages == ["stale symbols"]
    assert recovery.errors == []
    assert recovery.rebuilds == []


def test_successful_draw_clears_rebuild_attempt(tmp_path: Path) -> None:
    session = _session(status=WebSessionStatus.RUNNING)
    bridge = _FakeSurfaceBridge({session.session_id: _draw_result()})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,))
    monitor = _monitor(bridge, recovery)
    monitor._first_frame_rebuilds[session.session_id] = 1

    monitor.draw_visible_sessions(web_root=tmp_path)

    assert monitor._first_frame_rebuilds == {}


def test_filtered_draw_keeps_rebuild_attempt_for_visible_session(tmp_path: Path) -> None:
    first = _session("ses_first")
    second = _session("ses_second", status=WebSessionStatus.RUNNING)
    bridge = _FakeSurfaceBridge({"ses_second": _draw_result()})
    recovery = _FakeLifecycle(visible_ids=("ses_first", "ses_second"), sessions=(first, second))
    monitor = _monitor(bridge, recovery)
    monitor._first_frame_rebuilds[first.session_id] = 1

    monitor.draw_visible_sessions(web_root=tmp_path, session_ids=(second.session_id,))

    assert monitor._first_frame_rebuilds == {first.session_id: 1}


def test_failed_rebuild_clears_rebuild_attempt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(draw_monitor_module.time, "monotonic", lambda: 10.0)
    session = _session()
    bridge = _FakeSurfaceBridge({session.session_id: _failure(message="runtime missing")})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,), waiting_since=1.0)
    recovery.rebuild_result = replace(session, status=WebSessionStatus.ERROR)
    monitor = _monitor(bridge, recovery)

    monitor.draw_visible_sessions(web_root=tmp_path)

    assert recovery.rebuilds == [(session.session_id, "runtime missing")]
    assert monitor._first_frame_rebuilds == {}


@pytest.mark.parametrize("failure_kind", ["first_frame", "source_terminal", "gpu_copy_pending"])
def test_async_teardown_preserves_single_rebuild_budget(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure_kind: Literal["first_frame", "source_terminal", "gpu_copy_pending"],
) -> None:
    reset_lifecycle_state()
    now = [1.0]
    monkeypatch.setattr(draw_monitor_module.time, "monotonic", lambda: now[0])
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    native = _FakeBridge(
        stop_statuses=(NativeTeardownStatus.PENDING,),
        teardown_statuses=(NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE),
    )
    harness = _LifecycleHarness(tmp_path, bridge=native)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.prepare_visible_draw_ids(None)
    source_terminal = failure_kind == "source_terminal"
    failure = _failure(import_status=int(WindowsImportStatus.SOURCE_TOKEN_TERMINAL) if source_terminal else 0)
    if failure_kind == "gpu_copy_pending":
        failure = _failure(
            status=int(WindowsImportStatus.GPU_COPY_PENDING),
            receive_status=0,
            import_status=int(WindowsImportStatus.GPU_COPY_PENDING),
            message="windows CEF GPU copy pending; drew cached GPU texture",
        )
    bridge = _FakeSurfaceBridge({session.session_id: failure})
    monitor = VisibleSurfaceDrawMonitor(
        session_store=harness.store,
        surface_bridge=cast(SurfaceBridgeCoordinator, bridge),
        lifecycle=harness.transactions,
    )
    now[0] = 10.0
    monitor.draw_visible_sessions(web_root=tmp_path)
    assert harness.registry.closed == [session.session_id]
    assert harness.transactions.visible_session_ids() == ()

    # Physical destruction spans two draw checks while the logical session survives.
    for _ in range(2):
        assert monitor.draw_visible_sessions(web_root=tmp_path) == ()
        assert monitor._first_frame_rebuilds == {session.session_id: 1}
    monitor.draw_visible_sessions(web_root=tmp_path)
    if not source_terminal:
        assert harness.transactions.visible_session_ids() == (session.session_id,)
        now[0] = 11.0
        monitor.draw_visible_sessions(web_root=tmp_path)
        now[0] = 20.0
        monitor.draw_visible_sessions(web_root=tmp_path)

    ended = harness.store.get_session(session.session_id)
    assert ended is not None and ended.status is WebSessionStatus.ERROR
    assert ended.error_code is (
        WebSessionErrorCode.GPU_IMPORT_FAILED if source_terminal else WebSessionErrorCode.FIRST_FRAME_TIMEOUT
    )
    assert monitor._first_frame_rebuilds == {}
    assert len(native.start_calls) == 2
    monitor.draw_visible_sessions(web_root=tmp_path)
    assert not harness.transactions.needs_lifecycle_draw_context()
    reset_lifecycle_state()


@pytest.mark.parametrize("status", [None, WebSessionStatus.CLOSED, WebSessionStatus.ERROR])
def test_finished_logical_session_clears_rebuild_budget(tmp_path: Path, status: WebSessionStatus | None) -> None:
    session = _session()
    recovery = _FakeLifecycle(visible_ids=(), sessions=() if status is None else (replace(session, status=status),))
    monitor = _monitor(_FakeSurfaceBridge({}), recovery)
    monitor._first_frame_rebuilds[session.session_id] = 1

    monitor.draw_visible_sessions(web_root=tmp_path)

    assert monitor._first_frame_rebuilds == {}


@pytest.mark.parametrize("frame_kind", ["cached", "old_width", "old_height", "missing", "correct"])
@pytest.mark.parametrize(
    ("css_size", "scale", "frame_size"),
    [((120, 90), 2.0, (240, 180)), ((360, 240), 2.275, (820, 546)), ((360, 240), 1.3125, (473, 315))],
)
def test_geometry_wait_uses_actual_frame_and_keeps_rebuild_limit(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    frame_kind: str,
    css_size: tuple[int, int],
    scale: float,
    frame_size: tuple[int, int],
) -> None:
    from nexus_web.runtime.geometry import WebSessionGeometry, expected_web_window_pixel_size
    from nexus_web.runtime.session.surface import native_bridge as bridge_module
    from nexus_web.runtime.session.surface.native_bridge import NativeSessionBridge
    from qa.tests.runtime.session.test_surface_bridge import _FakeNativeBridge

    reset_lifecycle_state()
    now = [1.0]
    monkeypatch.setattr(draw_monitor_module.time, "monotonic", lambda: now[0])
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.prepare_visible_draw_ids(None)
    harness.store.activate_context(
        session.session_id,
        document_id="doc",
        context_token="token",
        url=session.source.value,
        trusted=True,
        helper_epoch=42,
    )
    harness.store.mark_first_frame_ready(session.session_id, "initial frame")
    css = WebViewportSize(*css_size)
    pixel = expected_web_window_pixel_size(css, scale)
    geometry = WebSessionGeometry(WebWindowRect(1, 2, pixel.width, pixel.height), css, pixel, scale)
    waiting = harness.transactions.update_visible_session_geometry(session.session_id, geometry, web_root=tmp_path)
    assert waiting.status is WebSessionStatus.WAITING_FIRST_FRAME
    waiting_since = harness.transactions.first_frame_wait_started(session.session_id)
    result = replace(_draw_result(), fresh_frame=True, surface_width=frame_size[0], surface_height=frame_size[1])
    if frame_kind == "cached":
        result = replace(result, fresh_frame=False)
    elif frame_kind == "old_width":
        result = replace(result, surface_width=frame_size[0] - 1)
    elif frame_kind == "old_height":
        result = replace(result, surface_height=frame_size[1] - 1)
    elif frame_kind == "missing":
        result = _failure(message="missing frame")
    native = _FakeNativeBridge()

    def draw_slot(*, slot_id: int, x: int, y: int, width: int, height: int) -> WebFrameDrawResult:
        del slot_id, x, y, width, height
        return result

    monkeypatch.setattr(native, "draw_slot", draw_slot)
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=lambda _root, _layout: cast(NativeSessionBridge, native),
        bridge_symbol_matcher=lambda _bridge, _root, _layout: True,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, native)
    monkeypatch.setattr(bridge_module, "current_native_bridge_platform", lambda: harness.startup.layout)
    monitor = VisibleSurfaceDrawMonitor(
        session_store=harness.store,
        surface_bridge=coordinator,
        lifecycle=harness.transactions,
    )
    now[0] = 8.9
    monitor.draw_visible_sessions(web_root=tmp_path)
    current = harness.store.get_session(session.session_id)
    assert current is not None
    if frame_kind == "correct":
        assert current.status is WebSessionStatus.RUNNING
        assert harness.transactions.first_frame_wait_started(session.session_id) is None
        assert harness.registry.closed == []
    else:
        assert current.status is WebSessionStatus.WAITING_FIRST_FRAME
        assert harness.transactions.first_frame_wait_started(session.session_id) == waiting_since
        assert harness.registry.closed == []
        now[0] = 9.1
        monitor.draw_visible_sessions(web_root=tmp_path)
        assert harness.registry.closed == [session.session_id]
        harness.transactions.prepare_visible_draw_ids(None)
        harness.store.activate_context(
            session.session_id,
            document_id="rebuilt",
            context_token="new-token",
            url=session.source.value,
            trusted=True,
            helper_epoch=42,
        )
        now[0] = 10.0
        monitor.draw_visible_sessions(web_root=tmp_path)
        assert monitor._first_frame_rebuilds == {session.session_id: 1}
        now[0] = 18.0
        monitor.draw_visible_sessions(web_root=tmp_path)
        ended = harness.store.get_session(session.session_id)
        assert ended is not None and ended.status is WebSessionStatus.ERROR
        assert ended.error_code is WebSessionErrorCode.FIRST_FRAME_TIMEOUT
        assert len(harness.bridge.start_calls) == 2
    reset_lifecycle_state()


def test_geometry_change_invalidates_frame_received_before_context(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web.runtime.geometry import WebSessionGeometry

    reset_lifecycle_state()
    now = [1.0]
    monkeypatch.setattr(draw_monitor_module.time, "monotonic", lambda: now[0])
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.store.mark_first_frame_ready(session.session_id, "frame before context") is None
    now[0] = 2.0
    harness.transactions.update_visible_session_geometry(
        session.session_id,
        WebSessionGeometry(WebWindowRect(1, 2, 120, 90), WebViewportSize(120, 90), WebBackingPixelSize(120, 90), 1.0),
        web_root=tmp_path,
    )
    current = harness.store.activate_context(
        session.session_id,
        document_id="doc",
        context_token="token",
        url=session.source.value,
        trusted=True,
        helper_epoch=42,
    )
    assert current.status is WebSessionStatus.WAITING_FIRST_FRAME
    assert harness.transactions.first_frame_wait_started(session.session_id) == 1.0
    assert harness.store.mark_first_frame_ready(session.session_id, "new frame") is not None
    reset_lifecycle_state()


def test_success_before_create_ack_does_not_clear_rebuild_attempt(tmp_path: Path) -> None:
    session = _session(status=WebSessionStatus.WAITING_CREATE_ACK)
    bridge = _FakeSurfaceBridge({session.session_id: replace(_draw_result(), fresh_frame=True)})
    recovery = _FakeLifecycle(visible_ids=(session.session_id,), sessions=(session,), waiting_since=None)
    monitor = _monitor(bridge, recovery)
    monitor._first_frame_rebuilds[session.session_id] = 1

    monitor.draw_visible_sessions(web_root=tmp_path)

    assert monitor._first_frame_rebuilds == {session.session_id: 1}
    assert recovery.rebuilds == []
    assert recovery.errors == []
