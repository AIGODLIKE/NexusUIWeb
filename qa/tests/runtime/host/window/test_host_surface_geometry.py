from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web import web
from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.interaction import (
    WebDragRect,
    WebDragRegionMode,
    WebDragSnapshot,
    WebHitTestMode,
)
from nexus_web.contracts.session import WebSessionInfo
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.contracts.window import (
    WebInteractionPolicy,
    WebViewportSize,
    WebWindowRect,
    WebWindowSpec,
)
from nexus_web.host import (
    WebHostAreaKey,
    WebHostPointerEvent,
    WebHostPointerEventKind,
    WebHostPointerState,
    WebWindowRegistry,
    dispatch_web_host_pointer_event,
    hit_test_web_host_pointer,
    plan_web_window_session,
)
from nexus_web.host.input.pointer import (
    PointerDragPhase,
)
from nexus_web.host.window.display_refresh import WebHostDisplayRefreshState, _sync_display_surface_geometry
from nexus_web.host.window.registry import WebWindowRecord
from nexus_web.host.window.surface_geometry import WebHostSurfaceGeometryScheduler
from nexus_web.host.window.surface_geometry import geometry as surface_geometry_module
from nexus_web.runtime.input.ime.platform.macos.native_window_registry import MacOSNativeViewSnapshot
from nexus_web.runtime.input.protocol import (
    WEB_POINTER_BUTTON_LEFT,
)
from qa.tests.runtime.host._host_fakes import (
    _FakeLoopRuntime,
    _session_from_request,
)


@pytest.mark.parametrize("refresh_hz", [60.0, 120.0])
@pytest.mark.parametrize("failure", ["none", "exception", "not_running"])
def test_cross_screen_geometry_is_sent_once_after_settling_at_unchanged_scale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, refresh_hz: float, failure: str
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    registry = WebWindowRegistry()
    sessions: list[WebSessionInfo] = []
    for number in (1, 2):
        plan = plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key=f"window-{number}",
            spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
            default_root=tmp_path,
            area_key=WebHostAreaKey(window_pointer=number, area_pointer=20),
        )
        registry.register(replace(plan.record, display_refresh_hz=refresh_hz, cef_target_fps=120))
        registry.bind_session(
            plugin_id="plugin.host",
            window_key=f"window-{number}",
            session_id=f"session-{number}",
            surface_id=f"surface-{number}",
        )
        sessions.append(_session_from_request(plan.session_request, session_id=f"session-{number}"))
    geometry = WebSurfaceScreenGeometry(1, 100, 100, 200, 180, 100, 80, 1.0)
    positions = {"session-1": geometry, "session-2": geometry}
    runtime = _FakeLoopRuntime(tuple(sessions))
    state = WebHostDisplayRefreshState()
    original_sync = runtime.sync_visible_session_surface_geometry
    fail_next = False

    def send(session_id: str, geometry: WebSurfaceScreenGeometry) -> WebHelperProcessInfo:
        nonlocal fail_next
        if fail_next:
            fail_next = False
            if failure == "exception":
                raise RuntimeError("Temporary screen notification failure")
            return replace(original_sync(session_id, geometry), status=WebHelperStatus.STOPPED)
        return original_sync(session_id, geometry)

    monkeypatch.setattr(runtime, "sync_visible_session_surface_geometry", send)

    def tick() -> int:
        return _sync_display_surface_geometry(
            registry=registry,
            state=state,
            runtime=runtime,
            geometry_for_record=lambda record: positions.get(record.session_id or ""),
        )

    assert tick() == 0
    assert tick() == 2
    assert tick() == 0
    moved = replace(geometry, screen_left_px=-1500, screen_right_px=-1400)
    positions["session-1"] = moved
    assert tick() == 0
    positions["session-1"] = replace(moved, screen_top_px=200, screen_bottom_px=280)
    assert tick() == 0
    if failure != "none":
        fail_next = True
        assert tick() == 0
        assert state.applied_geometry["session-1"].geometry == geometry
    assert tick() == 1
    assert tick() == 0
    assert runtime.surface_geometry_updates[-1] == ("session-1", positions["session-1"])
    assert len(runtime.surface_geometry_updates) == 3 + (failure == "not_running")
    assert all(
        record.scale_factor == 1.0 and record.display_refresh_hz == refresh_hz for record in registry.list_records()
    )
    runtime.sessions = tuple(replace(item, connection_epoch=item.connection_epoch + 1) for item in runtime.sessions)
    assert tick() == 0
    assert tick() == 2
    assert tick() == 0
    registry.bind_session(plugin_id="plugin.host", window_key="window-1", session_id="reopened", surface_id="reopened")
    runtime.sessions = (*runtime.sessions, replace(runtime.sessions[0], session_id="reopened"))
    positions["reopened"] = moved
    assert tick() == 0
    assert "session-1" not in state.applied_geometry
    assert tick() == 1
    registry.clear()
    assert tick() == 0
    assert state.pending_geometry == {}
    assert state.applied_geometry == {}


@pytest.mark.parametrize(("scale", "expected"), [(2.0, (-201, -297)), (3.0, (-302, -446)), (4.0, (-402, -594))])
def test_macos_surface_projection_preserves_fractional_screen_points(
    monkeypatch: pytest.MonkeyPatch,
    scale: float,
    expected: tuple[int, int],
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    record = cast(
        WebWindowRecord,
        SimpleNamespace(area_key=area_key, scale_factor=scale),
    )
    snapshot = MacOSNativeViewSnapshot(
        blender_window_ptr=10,
        ns_window_ptr=99,
        content_view_ptr=98,
        target_view_ptr=97,
    )

    def resolve_native_window(_window_pointer: int) -> int:
        return snapshot.ns_window_ptr

    def screen_top() -> float:
        return 1152.0

    def blender_to_cocoa(*_args: object, **_kwargs: object) -> tuple[float, float]:
        return (-100.5, 1300.5)

    monkeypatch.setattr(
        "nexus_web.runtime.input.ime.platform.macos.native_window_registry.resolve_native_window",
        resolve_native_window,
    )
    monkeypatch.setattr(
        "nexus_web.runtime.input.ime.platform.macos.positioning.primary_screen_top",
        screen_top,
    )
    monkeypatch.setattr(
        "nexus_web.runtime.input.ime.platform.macos.positioning.blender_to_cocoa",
        blender_to_cocoa,
    )

    projector = surface_geometry_module._macos_screen_projector(record, region_x=0, region_y=0)

    assert projector is not None
    assert projector(0.0, 0.0) == expected


def test_background_macos_projection_does_not_observe_an_unknown_window(monkeypatch: pytest.MonkeyPatch) -> None:
    record = cast(WebWindowRecord, SimpleNamespace(area_key=WebHostAreaKey(10, 20)))
    projections: list[WebWindowRecord] = []
    monkeypatch.setattr(surface_geometry_module, "is_macos", lambda: True)

    def unobserved(_ptr: int) -> None:
        return None

    monkeypatch.setattr(
        "nexus_web.runtime.input.ime.platform.macos.native_window_registry.resolve_native_view", unobserved
    )

    def project(record: WebWindowRecord) -> None:
        projections.append(record)

    monkeypatch.setattr(surface_geometry_module, "helper_surface_geometry_for_record", project)
    assert surface_geometry_module.observed_helper_surface_geometry_for_record(record) is None
    assert projections == []


@pytest.mark.parametrize("bound", [False, True])
def test_windows_surface_projection_uses_its_own_observed_window(monkeypatch: pytest.MonkeyPatch, bound: bool) -> None:
    from nexus_web.runtime.input import windows_native_window

    record = cast(WebWindowRecord, SimpleNamespace(area_key=WebHostAreaKey(10, 20)))
    windows_native_window.remember_windows_native_window(window_pointer=10, hwnd=100)
    windows_native_window.remember_windows_native_window(window_pointer=11, hwnd=200)

    def valid_window(hwnd: int) -> bool:
        return bound and hwnd == 100

    monkeypatch.setattr(
        "nexus_web.runtime.input.ime.platform.windows.screen_projection.is_current_process_window",
        valid_window,
    )
    calls: list[int] = []

    def project(_rx: int, _ry: int, _x: float, _y: float, *, hwnd: int) -> tuple[int, int]:
        calls.append(hwnd)
        return (-100, 200)

    monkeypatch.setattr("nexus_web.runtime.input.ime.platform.windows.screen_projection.blender_to_screen", project)
    projector = surface_geometry_module._windows_screen_projector(record, region_x=0, region_y=0)
    if bound:
        assert projector is not None and projector(0.0, 0.0) == (-100, 200)
        assert calls == [100]
    else:
        assert projector is None and calls == []


def test_dispatch_web_host_pointer_syncs_surface_geometry_before_web_down(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def helper_surface_geometry_for_record(_record: object) -> WebSurfaceScreenGeometry:
        return WebSurfaceScreenGeometry(
            geometry_sequence=1,
            screen_left_px=31,
            screen_top_px=41,
            screen_right_px=431,
            screen_bottom_px=241,
            view_width_dip=100,
            view_height_dip=80,
            scale_factor=1.0,
        )

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="web-down",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="web-down",
        session_id="session-web-down",
        surface_id="surface-session-web-down",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-web-down"),
        interaction=WebInteractionPolicy(
            transparent=True,
            hit_test=WebHitTestMode.RECTANGLE,
            drag_region=WebDragRegionMode.NONE,
        ),
    )
    runtime = _FakeLoopRuntime((session,))
    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        helper_surface_geometry_for_record,
    )

    result = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=20.0,
            y=60.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(),
    )

    assert len(runtime.surface_geometry_updates) == 1
    assert runtime.surface_geometry_updates[0][0] == "session-web-down"
    assert len(runtime.pointer_commands) == 1
    assert [item.message for item in result.helper_results] == [
        "surface geometry synced",
        "pointer dispatched",
    ]


def test_hit_test_web_host_pointer_separates_css_drag_and_no_drag_regions(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="drag",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="drag",
        session_id="session-drag",
        surface_id="surface-session-drag",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-drag"),
        interaction=WebInteractionPolicy(
            transparent=True,
            hit_test=WebHitTestMode.RECTANGLE,
            drag_region=WebDragRegionMode.CSS,
        ),
        drag_snapshot=WebDragSnapshot(
            version=1,
            surface_size=WebViewportSize(width=100, height=80),
            drag_rects=(WebDragRect(x=0.0, y=0.0, width=100.0, height=40.0),),
            no_drag_rects=(WebDragRect(x=10.0, y=0.0, width=20.0, height=20.0),),
        ),
    )
    runtime = _FakeLoopRuntime((session,))

    drag_hit = hit_test_web_host_pointer(area_key=area_key, x=50.0, y=70.0, registry=registry, runtime=runtime)
    no_drag_hit = hit_test_web_host_pointer(area_key=area_key, x=15.0, y=70.0, registry=registry, runtime=runtime)

    assert drag_hit is not None
    assert drag_hit.decision.owner.value == "window_drag"
    assert no_drag_hit is not None
    assert no_drag_hit.decision.owner.value == "web"


def test_dispatch_web_host_pointer_drags_css_region_and_syncs_geometry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _IMEBinding:
        def __init__(self) -> None:
            self.bind_calls = 0
            self.unbind_calls = 0

        def bind_focus(self, *, blender_window_ptr: int, area_pointer: int) -> None:
            del blender_window_ptr, area_pointer
            self.bind_calls += 1

        def unbind_focus(self) -> None:
            self.unbind_calls += 1

    def helper_surface_geometry_for_record(_record: object) -> WebSurfaceScreenGeometry:
        return WebSurfaceScreenGeometry(
            geometry_sequence=1,
            screen_left_px=31,
            screen_top_px=41,
            screen_right_px=431,
            screen_bottom_px=241,
            view_width_dip=100,
            view_height_dip=80,
            scale_factor=1.0,
        )

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="drag-window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="drag-window",
        session_id="session-drag-window",
        surface_id="surface-session-drag-window",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-drag-window"),
        interaction=WebInteractionPolicy(
            transparent=True,
            hit_test=WebHitTestMode.RECTANGLE,
            drag_region=WebDragRegionMode.CSS,
        ),
        drag_snapshot=WebDragSnapshot(
            version=1,
            surface_size=WebViewportSize(width=100, height=80),
            drag_rects=(WebDragRect(x=0.0, y=0.0, width=100.0, height=40.0),),
            no_drag_rects=(),
        ),
    )
    runtime = _FakeLoopRuntime((session,))
    state = WebHostPointerState()
    binding = _IMEBinding()
    monkeypatch.setattr(
        "nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding",
        lambda: binding,
    )
    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        helper_surface_geometry_for_record,
    )

    down = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=50.0,
            y=70.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    move = dispatch_web_host_pointer_event(
        WebHostPointerEvent(kind=WebHostPointerEventKind.MOVE, area_key=area_key, x=80.0, y=90.0),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    assert runtime.surface_geometry_updates == []
    up = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.UP,
            area_key=area_key,
            x=80.0,
            y=90.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    record = registry.get(plugin_id="plugin.host", window_key="drag-window")

    assert down.focused_session_id == "session-drag-window"
    assert down.dragging_session_id is None
    assert move.dragging_session_id == "session-drag-window"
    assert move.dragged_record is not None
    assert move.dragged_record.rect == WebWindowRect(x=30, y=20, width=100, height=80)
    assert move.geometry_session is not None
    assert move.geometry_session.rect == WebWindowRect(x=30, y=20, width=100, height=80)
    assert move.target is not None
    assert move.target.session.rect == WebWindowRect(x=30, y=20, width=100, height=80)
    assert runtime.geometry_updates == [("session-drag-window", WebWindowRect(x=30, y=20, width=100, height=80))]
    assert len(runtime.surface_geometry_updates) == 1
    assert runtime.surface_geometry_updates[0][0] == "session-drag-window"
    assert runtime.pointer_commands == []
    assert binding.bind_calls == 0
    assert binding.unbind_calls == 0
    assert record is not None
    assert record.manual_position == (30.0, 20.0)
    assert up.dragging_session_id is None
    assert state.dragging_session_id is None


def test_dispatch_web_host_pointer_clicking_drag_region_does_not_flush_clean_geometry(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _IMEBinding:
        def __init__(self) -> None:
            self.bind_calls = 0
            self.unbind_calls = 0

        def bind_focus(self, **kwargs: object) -> None:
            del kwargs
            self.bind_calls += 1

        def unbind_focus(self) -> None:
            self.unbind_calls += 1

    def helper_surface_geometry_for_record(_record: object) -> WebSurfaceScreenGeometry:
        raise AssertionError("clean drag click must not compute helper geometry")

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="drag-window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="drag-window",
        session_id="session-drag-window",
        surface_id="surface-session-drag-window",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-drag-window"),
        interaction=WebInteractionPolicy(
            transparent=True,
            hit_test=WebHitTestMode.RECTANGLE,
            drag_region=WebDragRegionMode.CSS,
        ),
        drag_snapshot=WebDragSnapshot(
            version=1,
            surface_size=WebViewportSize(width=100, height=80),
            drag_rects=(WebDragRect(x=0.0, y=0.0, width=100.0, height=40.0),),
            no_drag_rects=(),
        ),
    )
    runtime = _FakeLoopRuntime((session,))
    state = WebHostPointerState()
    binding = _IMEBinding()
    monkeypatch.setattr(
        "nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding",
        lambda: binding,
    )
    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        helper_surface_geometry_for_record,
    )

    down = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=50.0,
            y=70.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    up = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.UP,
            area_key=area_key,
            x=50.0,
            y=70.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert down.dragging_session_id is None
    assert state.drag_phase == PointerDragPhase.NONE
    assert up.dragging_session_id is None
    assert runtime.geometry_updates == []
    assert runtime.surface_geometry_updates == []
    assert binding.bind_calls == 0
    assert binding.unbind_calls == 0


def test_dispatch_web_host_pointer_flushes_drag_geometry_on_blur(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _IMEBinding:
        def unbind_focus(self) -> None:
            return None

    def helper_surface_geometry_for_record(_record: object) -> WebSurfaceScreenGeometry:
        return WebSurfaceScreenGeometry(
            geometry_sequence=1,
            screen_left_px=31,
            screen_top_px=41,
            screen_right_px=431,
            screen_bottom_px=241,
            view_width_dip=100,
            view_height_dip=80,
            scale_factor=1.0,
        )

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="drag-window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="drag-window",
        session_id="session-drag-window",
        surface_id="surface-session-drag-window",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-drag-window"),
        interaction=WebInteractionPolicy(
            transparent=True,
            hit_test=WebHitTestMode.RECTANGLE,
            drag_region=WebDragRegionMode.CSS,
        ),
        drag_snapshot=WebDragSnapshot(
            version=1,
            surface_size=WebViewportSize(width=100, height=80),
            drag_rects=(WebDragRect(x=0.0, y=0.0, width=100.0, height=40.0),),
            no_drag_rects=(),
        ),
    )
    runtime = _FakeLoopRuntime((session,))
    state = WebHostPointerState()
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: _IMEBinding())
    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        helper_surface_geometry_for_record,
    )

    dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=50.0,
            y=70.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    dispatch_web_host_pointer_event(
        WebHostPointerEvent(kind=WebHostPointerEventKind.MOVE, area_key=area_key, x=80.0, y=90.0),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert runtime.surface_geometry_updates == []
    blurred = dispatch_web_host_pointer_event(
        WebHostPointerEvent(kind=WebHostPointerEventKind.BLUR, area_key=area_key, x=500.0, y=500.0),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert blurred.dragging_session_id is None
    assert state.dragging_session_id is None
    assert len(runtime.surface_geometry_updates) == 1
    assert runtime.surface_geometry_updates[0][0] == "session-drag-window"


def test_surface_geometry_flush_keeps_pending_record_when_geometry_is_unavailable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    record = registry.bind_session(
        plugin_id="plugin.host",
        window_key="window",
        session_id="session-window",
        surface_id="surface-session-window",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-window"),))
    scheduler = WebHostSurfaceGeometryScheduler()
    scheduler.mark_dirty(record)

    def helper_surface_geometry_for_record(_record: object) -> None:
        return None

    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        helper_surface_geometry_for_record,
    )

    result = scheduler.flush_record(runtime, record, owner_label="Test")

    assert result is None
    assert scheduler._pending_records == {("plugin.host", "window"): record}
    assert runtime.surface_geometry_updates == []


def test_surface_geometry_flush_skips_clean_record(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    record = registry.bind_session(
        plugin_id="plugin.host",
        window_key="window",
        session_id="session-window",
        surface_id="surface-session-window",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-window"),))
    scheduler = WebHostSurfaceGeometryScheduler()

    def helper_surface_geometry_for_record(_record: object) -> WebSurfaceScreenGeometry:
        raise AssertionError("clean records must not compute helper geometry")

    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        helper_surface_geometry_for_record,
    )

    result = scheduler.flush_record(runtime, record, owner_label="Test")

    assert result is None
    assert scheduler._pending_records == {}
    assert runtime.surface_geometry_updates == []
