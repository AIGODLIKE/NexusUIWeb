from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.contracts.interaction import (
    WebDragRect,
    WebDragRegionMode,
    WebDragSnapshot,
    WebHitShape,
    WebHitShapeKind,
    WebHitSnapshot,
    WebHitTestMode,
)
from nexus_web.contracts.session import WebSessionInfo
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
    close_web_window,
    dispatch_web_host_pointer_event,
    get_web_host_pointer_state,
    hit_test_web_host_pointer,
    plan_web_window_session,
)
from nexus_web.host.input.cleanup import (
    WebHostInputDependencies,
)
from nexus_web.host.input.pointer import (
    PointerDragPhase,
    PointerPressTransaction,
    PointerSequenceOwner,
    PointerSequenceOwnerKind,
)
from nexus_web.runtime.input.protocol import (
    WEB_POINTER_BUTTON_LEFT,
    WebPointerInputKind,
)
from qa.tests.runtime.host._host_fakes import (
    _FakeLoopRuntime,
    _session_from_request,
)


def test_hit_test_web_host_pointer_uses_z_order_and_transparent_pass_through(tmp_path: Path) -> None:
    class _NoListRuntime(_FakeLoopRuntime):
        @override
        def list_active_sessions(self) -> tuple[WebSessionInfo, ...]:
            raise AssertionError("hit testing must use single-session lookup")

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    bottom_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="bottom",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    top_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="top",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(bottom_plan.record)
    registry.register(top_plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="bottom",
        session_id="session-bottom",
        surface_id="surface-session-bottom",
    )
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="top",
        session_id="session-top",
        surface_id="surface-session-top",
    )
    top_visible_shape = WebHitSnapshot(
        version=1,
        surface_size=WebViewportSize(width=100, height=80),
        shapes=(WebHitShape(kind=WebHitShapeKind.RECT, x=0.0, y=0.0, width=100.0, height=40.0),),
    )
    runtime = _NoListRuntime(
        (
            _session_from_request(bottom_plan.session_request, session_id="session-bottom"),
            replace(
                _session_from_request(top_plan.session_request, session_id="session-top"),
                interaction=WebInteractionPolicy(
                    transparent=True,
                    hit_test=WebHitTestMode.VISIBLE,
                    drag_region=WebDragRegionMode.NONE,
                ),
                hit_snapshot=top_visible_shape,
            ),
        )
    )

    pass_through_hit = hit_test_web_host_pointer(area_key=area_key, x=20.0, y=10.0, registry=registry, runtime=runtime)
    visible_hit = hit_test_web_host_pointer(area_key=area_key, x=20.0, y=70.0, registry=registry, runtime=runtime)

    assert pass_through_hit is not None
    assert pass_through_hit.record.window_key == "bottom"
    assert visible_hit is not None
    assert visible_hit.record.window_key == "top"


def test_hit_test_web_host_pointer_allows_visible_popup_rect(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="popup",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="popup",
        session_id="session-popup",
        surface_id="surface-session-popup",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-popup"),
        interaction=WebInteractionPolicy(
            transparent=True,
            hit_test=WebHitTestMode.VISIBLE,
            drag_region=WebDragRegionMode.NONE,
        ),
        hit_snapshot=WebHitSnapshot(
            version=1,
            surface_size=WebViewportSize(width=100, height=80),
            shapes=(),
        ),
        popup_rect=WebWindowRect(x=10, y=10, width=30, height=20),
    )
    runtime = _FakeLoopRuntime((session,))

    popup_hit = hit_test_web_host_pointer(area_key=area_key, x=20.0, y=65.0, registry=registry, runtime=runtime)
    outside_hit = hit_test_web_host_pointer(area_key=area_key, x=60.0, y=65.0, registry=registry, runtime=runtime)

    assert popup_hit is not None
    assert popup_hit.record.window_key == "popup"
    assert popup_hit.decision.owner.value == "web"
    assert outside_hit is None


def test_hit_test_web_host_pointer_popup_rect_beats_drag_region(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="popup-drag",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="popup-drag",
        session_id="session-popup-drag",
        surface_id="surface-session-popup-drag",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-popup-drag"),
        interaction=WebInteractionPolicy(
            transparent=True,
            hit_test=WebHitTestMode.VISIBLE,
            drag_region=WebDragRegionMode.CSS,
        ),
        hit_snapshot=WebHitSnapshot(
            version=1,
            surface_size=WebViewportSize(width=100, height=80),
            shapes=(),
        ),
        drag_snapshot=WebDragSnapshot(
            version=1,
            surface_size=WebViewportSize(width=100, height=80),
            drag_rects=(WebDragRect(x=0.0, y=0.0, width=100.0, height=80.0),),
            no_drag_rects=(),
        ),
        popup_rect=WebWindowRect(x=10, y=10, width=30, height=20),
    )
    runtime = _FakeLoopRuntime((session,))

    popup_hit = hit_test_web_host_pointer(area_key=area_key, x=20.0, y=65.0, registry=registry, runtime=runtime)

    assert popup_hit is not None
    assert popup_hit.decision.owner.value == "web"


def test_dispatch_web_host_pointer_drag_releases_stale_ime_without_rebinding(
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
    state = WebHostPointerState(
        ime_session_id="session-old-ime",
        ime_window_key=("plugin.host", "old-ime"),
    )
    binding = _IMEBinding()
    monkeypatch.setattr(
        "nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding",
        lambda: binding,
    )

    result = dispatch_web_host_pointer_event(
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

    assert result.dragging_session_id is None
    assert state.drag_phase == PointerDragPhase.ARMED
    assert state.ime_session_id is None
    assert state.ime_window_key is None
    assert binding.unbind_calls == 1
    assert binding.bind_calls == 0


def test_dispatch_web_host_pointer_focuses_clicked_window_and_raises_z_order(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    first_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="first-focus",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    second_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="second-focus",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    first_record = registry.register(first_plan.record)
    second_record = registry.register(second_plan.record)
    registry.update_rect(
        plugin_id="plugin.host",
        window_key="second-focus",
        rect=WebWindowRect(x=200, y=0, width=100, height=80),
        manual_position=(200, 0),
    )
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="first-focus",
        session_id="session-first-focus",
        surface_id="surface-session-first-focus",
    )
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="second-focus",
        session_id="session-second-focus",
        surface_id="surface-session-second-focus",
    )
    runtime = _FakeLoopRuntime(
        (
            _session_from_request(first_plan.session_request, session_id="session-first-focus"),
            replace(
                _session_from_request(second_plan.session_request, session_id="session-second-focus"),
                rect=WebWindowRect(x=200, y=0, width=100, height=80),
            ),
        )
    )
    state = WebHostPointerState()
    state.ime_session_id = "session-second-focus"
    state.ime_window_key = ("plugin.host", "second-focus")

    result = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=10.0,
            y=10.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    focused = registry.get(plugin_id="plugin.host", window_key="first-focus")
    other = registry.get(plugin_id="plugin.host", window_key="second-focus")

    assert result.focused_record is not None
    assert result.focused_session_id == "session-first-focus"
    assert focused is not None
    assert other is not None
    assert focused.focused is True
    assert other.focused is False
    assert focused.z_index > first_record.z_index
    assert focused.z_index > second_record.z_index
    assert state.ime_session_id is None
    assert state.ime_window_key is None


def test_lifecycle_close_settles_web_state_and_quarantines_physical_press(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="pointer-lifecycle",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="pointer-lifecycle",
        session_id="session-pointer-lifecycle",
        surface_id="surface-session-pointer-lifecycle",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-pointer-lifecycle"),))
    state = get_web_host_pointer_state()
    state.active_owner = PointerSequenceOwner(
        kind=PointerSequenceOwnerKind.WEB,
        session_id="session-pointer-lifecycle",
        window_key=("plugin.host", "pointer-lifecycle"),
        area_key=area_key,
    )
    state.active_presses[WEB_POINTER_BUTTON_LEFT] = PointerPressTransaction(
        click_count=2,
        down_x=10.0,
        down_y=10.0,
        web_down_delivered=True,
    )
    state.hover_session_id = "session-pointer-lifecycle"
    state.hover_window_key = ("plugin.host", "pointer-lifecycle")

    close_web_window(
        plugin_id="plugin.host",
        window_key="pointer-lifecycle",
        registry=registry,
        runtime=runtime,
        input_dependencies=WebHostInputDependencies(
            pointer_runtime=runtime,
            pointer_state=state,
        ),
    )

    assert state.captured_session_id is None
    assert state.hover_session_id is None
    assert state.active_owner is not None
    assert state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
    assert state.web_buttons == 0
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT
    assert runtime.pointer_commands[-2][1].click_count == 2

    dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.UP,
            area_key=area_key,
            x=20.0,
            y=20.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert state.active_owner is None
    assert state.physical_buttons == 0


def test_dispatch_web_host_pointer_capture_release_uses_active_capture_before_hit_test(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="capture-release",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="capture-release",
        session_id="session-capture-release",
        surface_id="surface-session-capture-release",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-capture-release"),))
    state = WebHostPointerState(
        active_owner=PointerSequenceOwner(
            kind=PointerSequenceOwnerKind.WEB,
            session_id="session-capture-release",
            window_key=("plugin.host", "capture-release"),
            area_key=area_key,
        ),
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=1,
                down_x=10.0,
                down_y=10.0,
                web_down_delivered=True,
            )
        },
        hover_session_id="session-capture-release",
        hover_window_key=("plugin.host", "capture-release"),
    )

    result = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.CAPTURE_RELEASE,
            area_key=area_key,
            x=500.0,
            y=500.0,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert result.passed_through is False
    assert result.target is not None
    assert result.target.record.window_key == "capture-release"
    assert tuple(command.kind for _session_id, command in runtime.pointer_commands) == (
        WebPointerInputKind.UP,
        WebPointerInputKind.LEAVE,
    )
    release = runtime.pointer_commands[0][1]
    assert (release.coordinates.local.x, release.coordinates.local.y) == (10.0, 10.0)
    assert state.captured_session_id is None
    assert state.hover_session_id is None
    assert state.web_buttons == 0
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT
    assert state.active_owner is not None
    assert state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED


def test_dispatch_web_host_pointer_passes_through_over_blocking_panel(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="panel-overlap",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="panel-overlap",
        session_id="session-overlap",
        surface_id="surface-session-overlap",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-overlap"),))

    consumed = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=20.0,
            y=10.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(),
    )
    commands_after_normal_down = len(runtime.pointer_commands)
    passed = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=20.0,
            y=10.0,
            button=WEB_POINTER_BUTTON_LEFT,
            over_blocking_panel=True,
        ),
        registry=registry,
        runtime=runtime,
        state=WebHostPointerState(),
    )

    assert consumed.passed_through is False
    assert consumed.target is not None
    assert commands_after_normal_down == 1
    assert passed.passed_through is True
    assert passed.target is None
    assert len(runtime.pointer_commands) == commands_after_normal_down


def test_dispatch_web_host_pointer_keeps_capture_over_blocking_panel(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="capture-window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="capture-window",
        session_id="session-capture",
        surface_id="surface-session-capture",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-capture"),))
    state = WebHostPointerState()

    dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=20.0,
            y=10.0,
            button=WEB_POINTER_BUTTON_LEFT,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    assert state.captured_session_id == "session-capture"
    commands_after_down = len(runtime.pointer_commands)

    wheel = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.WHEEL,
            area_key=area_key,
            x=20.0,
            y=10.0,
            delta_y=-120,
            over_blocking_panel=True,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert wheel.passed_through is False
    assert wheel.target is not None
    assert len(runtime.pointer_commands) == commands_after_down + 1
    assert state.captured_session_id == "session-capture"


def test_dispatch_web_host_pointer_keeps_window_drag_when_down_over_blocking_panel(tmp_path: Path) -> None:
    # A DOWN raised mid window-drag reaches the over_blocking_panel guard (DOWN is
    # not short-circuited by the drag branches, unlike MOVE/UP). The guard's
    # ``dragging is None`` clause must keep the drag instead of passing through,
    # which would otherwise blur focus and abort the drag.
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="drag-panel",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="drag-panel",
        session_id="session-drag-panel",
        surface_id="surface-session-drag-panel",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-drag-panel"),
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
    blocked_down = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.DOWN,
            area_key=area_key,
            x=50.0,
            y=70.0,
            button=WEB_POINTER_BUTTON_LEFT,
            over_blocking_panel=True,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert down.dragging_session_id is None
    assert state.drag_phase == PointerDragPhase.ARMED
    assert blocked_down.passed_through is False
    assert state.drag_phase == PointerDragPhase.ARMED


def test_dispatch_web_host_pointer_leaves_hover_when_move_over_blocking_panel(tmp_path: Path) -> None:
    # A plain hover MOVE (no capture, no drag) crossing onto a Blender panel must
    # pass through and drop the Web window's hover state via a leave.
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="hover-window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="hover-window",
        session_id="session-hover",
        surface_id="surface-session-hover",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-hover"),))
    state = WebHostPointerState()

    hover = dispatch_web_host_pointer_event(
        WebHostPointerEvent(kind=WebHostPointerEventKind.MOVE, area_key=area_key, x=20.0, y=10.0),
        registry=registry,
        runtime=runtime,
        state=state,
    )
    leave = dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.MOVE,
            area_key=area_key,
            x=20.0,
            y=10.0,
            over_blocking_panel=True,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert hover.hover_session_id == "session-hover"
    assert leave.passed_through is True
    assert state.hover_session_id is None


def test_dispatch_web_host_pointer_drag_survives_geometry_update_failure(tmp_path: Path) -> None:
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
    runtime.fail_geometry_session_ids.add("session-drag-window")
    state = WebHostPointerState()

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
    move = dispatch_web_host_pointer_event(
        WebHostPointerEvent(kind=WebHostPointerEventKind.MOVE, area_key=area_key, x=80.0, y=90.0),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    # The runtime geometry sync raised, but the drag must not crash: the geometry
    # update is attempted, the WebSessionError is swallowed (routed to the unified
    # sink), and the move is reported as failed with no synced session.
    assert ("session-drag-window", WebWindowRect(x=30, y=20, width=100, height=80)) in runtime.geometry_updates
    assert move.failed is True
    assert move.dragged_record is None
    assert move.geometry_session is None
