from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.interaction import WebDragRect, WebDragRegionMode, WebDragSnapshot, WebHitTestMode
from nexus_web.contracts.session import WebSessionInfo
from nexus_web.contracts.window import WebInteractionPolicy, WebViewportSize, WebWindowSpec
from nexus_web.host import (
    WebHostAreaKey,
    WebHostPointerDispatchResult,
    WebHostPointerEvent,
    WebHostPointerEventKind,
    WebHostPointerState,
    WebWindowRegistry,
    dispatch_web_host_pointer_event,
    plan_web_window_session,
)
from nexus_web.host.input import cleanup as host_input_cleanup
from nexus_web.host.input.cleanup import deactivate_all_web_host_input, invalidate_web_host_record_input
from nexus_web.host.input.pointer import (
    PointerDragPhase,
    PointerSequenceOwnerKind,
    reconcile_released_pointer_buttons,
)
from nexus_web.runtime.input.protocol import (
    WEB_POINTER_BUTTON_LEFT,
    WEB_POINTER_BUTTON_MIDDLE,
    WEB_POINTER_BUTTON_NONE,
    WEB_POINTER_BUTTON_RIGHT,
    WebPointerInputCommand,
    WebPointerInputKind,
)
from qa.tests.runtime.host._host_fakes import _FakeLoopRuntime, _session_from_request


class _FailingPointerRuntime(_FakeLoopRuntime):
    def __init__(self, sessions: tuple[WebSessionInfo, ...]) -> None:
        super().__init__(sessions)
        self.fail_next_pointer = False

    @override
    def dispatch_pointer_input(
        self,
        session_id: str,
        command: WebPointerInputCommand,
    ) -> WebHelperProcessInfo:
        if self.fail_next_pointer:
            self.fail_next_pointer = False
            raise RuntimeError("pointer dispatch failed")
        result: WebHelperProcessInfo = super().dispatch_pointer_input(session_id, command)
        return result


class _StoppedPointerRuntime(_FakeLoopRuntime):
    @override
    def dispatch_pointer_input(
        self,
        session_id: str,
        command: WebPointerInputCommand,
    ) -> WebHelperProcessInfo:
        del session_id, command
        return WebHelperProcessInfo(
            status=WebHelperStatus.STOPPED,
            pid=None,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=None,
            last_exit_code=None,
            restart_count=0,
            message="helper is stopped",
        )


def _window(
    tmp_path: Path,
    *,
    window_key: str = "main",
    drag_region: bool = False,
    runtime_type: type[_FakeLoopRuntime] = _FakeLoopRuntime,
) -> tuple[WebHostAreaKey, WebWindowRegistry, _FakeLoopRuntime, WebHostPointerState]:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key=window_key,
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    session_id = f"session-{window_key}"
    registry.bind_session(
        plugin_id="plugin.host",
        window_key=window_key,
        session_id=session_id,
        surface_id=f"surface-{window_key}",
    )
    session = _session_from_request(plan.session_request, session_id=session_id)
    if drag_region:
        session = replace(
            session,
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
    runtime = runtime_type((session,))
    return area_key, registry, runtime, WebHostPointerState()


def _dispatch(
    kind: WebHostPointerEventKind,
    *,
    area_key: WebHostAreaKey,
    registry: WebWindowRegistry,
    runtime: _FakeLoopRuntime,
    state: WebHostPointerState,
    x: float,
    y: float,
    button: int = WEB_POINTER_BUTTON_NONE,
    click_count: int = 1,
    event_time_ms: float | None = None,
    double_click_time_ms: float = 350.0,
    double_click_distance: float = 3.0,
    modifiers: int = 0,
    owner_x: float | None = None,
    owner_y: float | None = None,
) -> WebHostPointerDispatchResult:
    return dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=kind,
            area_key=area_key,
            x=x,
            y=y,
            button=button,
            click_count=click_count,
            modifiers=modifiers,
            owner_x=owner_x,
            owner_y=owner_y,
            event_time_ms=event_time_ms,
            double_click_time_ms=double_click_time_ms,
            double_click_distance=double_click_distance,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )


def _drag_phase(state: WebHostPointerState) -> PointerDragPhase:
    return state.drag_phase


def _click(
    *,
    area_key: WebHostAreaKey,
    registry: WebWindowRegistry,
    runtime: _FakeLoopRuntime,
    state: WebHostPointerState,
    x: float,
    y: float,
    down_time_ms: float,
    up_time_ms: float,
    double_click_time_ms: float = 350.0,
    double_click_distance: float = 3.0,
) -> None:
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=x,
        y=y,
        button=WEB_POINTER_BUTTON_LEFT,
        event_time_ms=down_time_ms,
        double_click_time_ms=double_click_time_ms,
        double_click_distance=double_click_distance,
    )
    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=x,
        y=y,
        button=WEB_POINTER_BUTTON_LEFT,
        event_time_ms=up_time_ms,
        double_click_time_ms=double_click_time_ms,
        double_click_distance=double_click_distance,
    )


def test_native_release_reconciliation_settles_web_up_and_final_leave(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
        click_count=2,
    )
    _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=30.0,
        y=40.0,
    )

    result = reconcile_released_pointer_buttons(0, registry=registry, runtime=runtime, state=state)

    assert state.active_owner is None
    assert state.active_presses == {}
    assert state.delivered_web_point() is None
    assert [command.kind for command in result.commands] == [WebPointerInputKind.UP, WebPointerInputKind.LEAVE]
    forced_up = result.commands[0]
    assert (forced_up.coordinates.local.x, forced_up.coordinates.local.y) == (30.0, 40.0)
    assert forced_up.click_count == 2


def test_native_release_reconciliation_preserves_owner_until_final_button(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    for button in (WEB_POINTER_BUTTON_LEFT, WEB_POINTER_BUTTON_RIGHT):
        _dispatch(
            WebHostPointerEventKind.DOWN,
            area_key=area_key,
            registry=registry,
            runtime=runtime,
            state=state,
            x=20.0,
            y=20.0,
            button=button,
        )

    partial = reconcile_released_pointer_buttons(
        WEB_POINTER_BUTTON_LEFT,
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert state.active_owner is not None
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT
    assert [command.kind for command in partial.commands] == [WebPointerInputKind.UP]
    assert partial.commands[0].button == WEB_POINTER_BUTTON_RIGHT

    final = reconcile_released_pointer_buttons(0, registry=registry, runtime=runtime, state=state)
    assert state.active_owner is None
    assert [command.kind for command in final.commands] == [WebPointerInputKind.UP, WebPointerInputKind.LEAVE]


def test_native_release_reconciliation_clears_blender_owner_and_ignores_unknown_bits(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=500.0,
        y=500.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    result = reconcile_released_pointer_buttons(1 << 8, registry=registry, runtime=runtime, state=state)

    assert result.commands == ()
    assert state.active_owner is None


def test_native_release_reconciliation_protects_current_real_up(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    result = reconcile_released_pointer_buttons(
        0,
        protected_buttons=WEB_POINTER_BUTTON_LEFT,
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert result.commands == ()
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT


def test_double_click_release_inherits_count_and_duplicate_down_is_ignored(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)

    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
        click_count=2,
    )
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=99.0,
        y=99.0,
        button=WEB_POINTER_BUTTON_LEFT,
        click_count=1,
    )
    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
        click_count=1,
    )

    assert [(command.kind, command.click_count) for _session_id, command in runtime.pointer_commands] == [
        (WebPointerInputKind.DOWN, 2),
        (WebPointerInputKind.UP, 2),
    ]


def test_modal_press_release_sequence_reconstructs_double_click(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)

    _click(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        down_time_ms=100.0,
        up_time_ms=120.0,
    )
    _click(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=21.0,
        y=21.0,
        down_time_ms=300.0,
        up_time_ms=320.0,
    )

    assert [(command.kind, command.click_count) for _session_id, command in runtime.pointer_commands] == [
        (WebPointerInputKind.DOWN, 1),
        (WebPointerInputKind.UP, 1),
        (WebPointerInputKind.DOWN, 2),
        (WebPointerInputKind.UP, 2),
    ]


@pytest.mark.parametrize(
    ("second_down_time_ms", "second_x"),
    ((451.0, 20.0), (300.0, 24.0)),
)
def test_double_click_requires_native_time_and_distance(
    tmp_path: Path,
    second_down_time_ms: float,
    second_x: float,
) -> None:
    area_key, registry, runtime, state = _window(tmp_path)

    _click(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        down_time_ms=100.0,
        up_time_ms=120.0,
    )
    _click(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=second_x,
        y=20.0,
        down_time_ms=second_down_time_ms,
        up_time_ms=second_down_time_ms + 20.0,
    )

    button_commands = [
        command
        for _session_id, command in runtime.pointer_commands
        if command.kind in {WebPointerInputKind.DOWN, WebPointerInputKind.UP}
    ]
    assert [command.click_count for command in button_commands] == [1, 1, 1, 1]


def test_non_web_press_breaks_double_click_candidate(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)

    _click(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        down_time_ms=100.0,
        up_time_ms=120.0,
    )
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=500.0,
        y=500.0,
        button=WEB_POINTER_BUTTON_LEFT,
        event_time_ms=180.0,
    )
    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=500.0,
        y=500.0,
        button=WEB_POINTER_BUTTON_LEFT,
        event_time_ms=200.0,
    )
    _click(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        down_time_ms=250.0,
        up_time_ms=270.0,
    )

    button_commands = [
        command
        for _session_id, command in runtime.pointer_commands
        if command.kind in {WebPointerInputKind.DOWN, WebPointerInputKind.UP}
    ]
    assert [command.click_count for command in button_commands] == [1, 1, 1, 1]


def test_double_click_does_not_overlap_into_third_click(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)

    for down_time_ms in (100.0, 200.0, 300.0):
        _click(
            area_key=area_key,
            registry=registry,
            runtime=runtime,
            state=state,
            x=20.0,
            y=20.0,
            down_time_ms=down_time_ms,
            up_time_ms=down_time_ms + 20.0,
        )

    assert [command.click_count for _session_id, command in runtime.pointer_commands] == [1, 1, 2, 2, 1, 1]


def test_blender_owned_sequence_cannot_be_stolen_by_web(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)

    down = _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=500.0,
        y=500.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    move = _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
    )
    up = _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    assert down.passed_through and move.passed_through and up.passed_through
    assert runtime.pointer_commands == []
    assert state.active_owner is None


def test_failed_first_web_down_quarantines_sequence_until_real_up(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path, runtime_type=_FailingPointerRuntime)
    assert isinstance(runtime, _FailingPointerRuntime)
    runtime.fail_next_pointer = True

    down = _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    move = _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=30.0,
        y=30.0,
    )

    assert down.failed is True
    assert move.passed_through is False
    assert state.active_owner is not None
    assert state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT
    assert state.delivered_web_point() is None
    assert state.web_buttons == 0
    assert runtime.pointer_commands == []

    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=30.0,
        y=30.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    assert state.active_owner is None


def test_stopped_helper_result_quarantines_first_web_down(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path, runtime_type=_StoppedPointerRuntime)

    down = _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    assert down.failed is True
    assert down.helper_results[0].status == WebHelperStatus.STOPPED
    assert state.active_owner is not None
    assert state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT
    assert state.web_buttons == WEB_POINTER_BUTTON_NONE

    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    assert state.active_owner is None


def test_failed_additional_web_down_does_not_pollute_web_button_mask(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path, runtime_type=_FailingPointerRuntime)
    assert isinstance(runtime, _FailingPointerRuntime)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
        click_count=2,
    )
    runtime.fail_next_pointer = True
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=25.0,
        y=25.0,
        button=WEB_POINTER_BUTTON_RIGHT,
    )

    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT | WEB_POINTER_BUTTON_RIGHT
    assert state.web_buttons == WEB_POINTER_BUTTON_LEFT

    _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=30.0,
        y=30.0,
    )
    before_right_up = len(runtime.pointer_commands)
    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=30.0,
        y=30.0,
        button=WEB_POINTER_BUTTON_RIGHT,
    )
    assert len(runtime.pointer_commands) == before_right_up
    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=30.0,
        y=30.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    successful = [command for _session_id, command in runtime.pointer_commands]
    assert [command.buttons for command in successful] == [1, 1, 0]
    assert successful[-1].click_count == 2
    assert state.active_owner is None


def test_active_web_sequence_uses_owner_area_coordinates(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    other_area = WebHostAreaKey(window_pointer=10, area_pointer=21)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=other_area,
        registry=registry,
        runtime=runtime,
        state=state,
        x=5.0,
        y=6.0,
        owner_x=40.0,
        owner_y=50.0,
    )

    move = runtime.pointer_commands[-1][1]
    assert move.kind == WebPointerInputKind.MOVE
    assert (move.coordinates.local.x, move.coordinates.local.y) == (40.0, 50.0)


def test_missing_owner_area_coordinates_settles_instead_of_using_wrong_point(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    other_area = WebHostAreaKey(window_pointer=10, area_pointer=21)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
        click_count=2,
    )

    result = _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=other_area,
        registry=registry,
        runtime=runtime,
        state=state,
        x=5.0,
        y=6.0,
    )

    assert result.passed_through is False
    assert [command.kind for _session_id, command in runtime.pointer_commands] == [
        WebPointerInputKind.DOWN,
        WebPointerInputKind.UP,
        WebPointerInputKind.LEAVE,
    ]
    forced_up = runtime.pointer_commands[-2][1]
    assert (forced_up.coordinates.local.x, forced_up.coordinates.local.y) == (20.0, 20.0)
    assert forced_up.click_count == 2
    assert state.active_owner is not None
    assert state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT


def test_final_web_up_outside_surface_sends_leave(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=500.0,
        y=500.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    assert [command.kind for _session_id, command in runtime.pointer_commands] == [
        WebPointerInputKind.DOWN,
        WebPointerInputKind.UP,
        WebPointerInputKind.LEAVE,
    ]
    assert state.hover_session_id is None


def test_web_wheel_follows_active_owner_outside_surface(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    dispatch_web_host_pointer_event(
        WebHostPointerEvent(
            kind=WebHostPointerEventKind.WHEEL,
            area_key=area_key,
            x=500.0,
            y=500.0,
            delta_y=120,
        ),
        registry=registry,
        runtime=runtime,
        state=state,
    )

    session_id, wheel = runtime.pointer_commands[-1]
    assert session_id == "session-main"
    assert wheel.kind == WebPointerInputKind.WHEEL
    assert wheel.buttons == WEB_POINTER_BUTTON_LEFT


def test_window_drag_arms_before_threshold_and_ignores_right_release(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path, drag_region=True)
    other_area_key = WebHostAreaKey(window_pointer=10, area_pointer=21)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=50.0,
        y=70.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=52.0,
        y=70.0,
    )
    assert _drag_phase(state) == PointerDragPhase.ARMED
    assert runtime.geometry_updates == []

    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=52.0,
        y=70.0,
        button=WEB_POINTER_BUTTON_RIGHT,
    )
    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=52.0,
        y=70.0,
        button=WEB_POINTER_BUTTON_RIGHT,
    )
    assert _drag_phase(state) == PointerDragPhase.ARMED

    _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=other_area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=1.0,
        y=2.0,
        owner_x=53.0,
        owner_y=70.0,
    )
    assert _drag_phase(state) == PointerDragPhase.DRAGGING
    assert runtime.geometry_updates[-1][1].x == 3

    _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=53.0,
        y=70.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    assert state.active_owner is None
    assert _drag_phase(state) == PointerDragPhase.NONE


def test_native_release_ends_armed_window_drag_without_geometry_flush(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path, drag_region=True)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=50.0,
        y=70.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    before_flushes = len(runtime.surface_geometry_updates)

    reconcile_released_pointer_buttons(0, registry=registry, runtime=runtime, state=state)

    assert state.active_owner is None
    assert _drag_phase(state) == PointerDragPhase.NONE
    assert len(runtime.surface_geometry_updates) == before_flushes


def test_native_release_flushes_dragging_geometry_once(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path, drag_region=True)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=50.0,
        y=70.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    _dispatch(
        WebHostPointerEventKind.MOVE,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=60.0,
        y=70.0,
    )
    assert _drag_phase(state) == PointerDragPhase.DRAGGING
    assert state.surface_geometry_scheduler._pending_records

    reconcile_released_pointer_buttons(0, registry=registry, runtime=runtime, state=state)
    reconcile_released_pointer_buttons(0, registry=registry, runtime=runtime, state=state)

    assert state.active_owner is None
    assert state.surface_geometry_scheduler._pending_records == {}


def test_orphan_up_never_reaches_web(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)

    result = _dispatch(
        WebHostPointerEventKind.UP,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    assert result.passed_through is True
    assert runtime.pointer_commands == []


def test_dead_record_invalidation_does_not_send_pointer_commands(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    record = registry.get(plugin_id="plugin.host", window_key="main")
    assert record is not None
    before = len(runtime.pointer_commands)

    invalidate_web_host_record_input(record, registry=registry, state=state)

    assert len(runtime.pointer_commands) == before
    assert state.active_owner is not None
    assert state.active_owner.kind == PointerSequenceOwnerKind.CONSUMED
    assert state.web_buttons == 0
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT


def test_window_deactivation_resets_state_even_when_forced_pointer_up_fails(tmp_path: Path) -> None:
    area_key, registry, runtime, state = _window(tmp_path, runtime_type=_FailingPointerRuntime)
    assert isinstance(runtime, _FailingPointerRuntime)
    state.pending_blender_ui_exit_area_key = area_key
    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )
    runtime.fail_next_pointer = True

    result = deactivate_all_web_host_input(
        registry=registry,
        pointer_runtime=runtime,
        state=state,
    )

    assert result.pointer_result.failed is True
    assert state.active_owner is None
    assert state.active_presses == {}
    assert state.hover_session_id is None
    assert state.focused_session_id is None
    assert state.pending_blender_ui_exit_area_key is None


def test_pointer_focus_switch_clears_old_keyboard_owner_first(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key, registry, runtime, state = _window(tmp_path)
    state.focused_session_id = "session-old"
    state.focused_window_key = ("plugin.host", "old")
    flushed: list[str] = []

    def flush_old(*, session_id: str, **_kwargs: object) -> None:
        flushed.append(session_id)

    monkeypatch.setattr(host_input_cleanup, "flush_web_host_keyboard_ledger", flush_old)

    _dispatch(
        WebHostPointerEventKind.DOWN,
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        state=state,
        x=20.0,
        y=20.0,
        button=WEB_POINTER_BUTTON_LEFT,
    )

    assert flushed == ["session-old"]
    assert state.focused_session_id == "session-main"


@pytest.mark.parametrize("direction", [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)])
def test_opted_in_edges_resize_viewport_and_consume_complete_sequence(
    tmp_path: Path, direction: tuple[int, int]
) -> None:
    area, registry, runtime, state = _window(tmp_path)
    record = registry.list_records()[0]
    registry.set_resize_policy(record, web.window_size((100, 80), minimum=(70, 50), maximum=(130, 110), resizable=True))
    dx, dy = direction
    x, y = (1.0 if dx < 0 else 99.0 if dx else 50.0), (1.0 if dy < 0 else 79.0 if dy else 40.0)

    def dispatch(
        kind: WebHostPointerEventKind, x: float, y: float, button: int = WEB_POINTER_BUTTON_NONE
    ) -> WebHostPointerDispatchResult:
        return _dispatch(kind, area_key=area, registry=registry, runtime=runtime, state=state, x=x, y=y, button=button)

    down = dispatch(WebHostPointerEventKind.DOWN, x, y, WEB_POINTER_BUTTON_LEFT)
    assert down.target is not None and down.target.resize_direction == direction
    assert state.active_owner is not None and state.active_owner.kind == PointerSequenceOwnerKind.WINDOW_RESIZE
    moved = dispatch(WebHostPointerEventKind.MOVE, x + dx * 20, y + dy * 20)
    assert moved.geometry_session is not None
    updated = moved.geometry_session
    assert updated.css_viewport_size == WebViewportSize(width=120 if dx else 100, height=100 if dy else 80)
    if dx < 0:
        assert updated.rect.x + updated.rect.width == record.rect.x + record.rect.width
    if dy < 0:
        assert updated.rect.y + updated.rect.height == record.rect.y + record.rect.height
    dispatch(WebHostPointerEventKind.DOWN, x, y, WEB_POINTER_BUTTON_RIGHT)
    dispatch(WebHostPointerEventKind.UP, x + dx * 25, y + dy * 25, WEB_POINTER_BUTTON_LEFT)
    assert state.resize_origin is None
    after_left = registry.list_records()[0]
    dispatch(WebHostPointerEventKind.MOVE, x + 100, y + 100)
    assert registry.list_records()[0] == after_left
    dispatch(WebHostPointerEventKind.UP, x, y, WEB_POINTER_BUTTON_RIGHT)
    assert state.active_owner is None
    assert runtime.pointer_commands == []


@pytest.mark.parametrize("direction", [(-1, -1), (1, 1)])
def test_resize_stops_inside_area_without_moving_opposite_corner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, direction: tuple[int, int]
) -> None:
    from nexus_web.contracts.window import WebWindowRect
    from nexus_web.host.input.pointer.resize import _constrained_geometry, resized_geometry
    from nexus_web.host.input.pointer.types import WindowResizeOrigin
    from nexus_web.host.window.titlebar_recovery import WebTitlebarContainerRect

    area, registry, _runtime, _state = _window(tmp_path)
    rect = WebWindowRect(40, 50, 131, 105)
    record = replace(registry.list_records()[0], rect=rect, scale_factor=1.3125)
    container = WebTitlebarContainerRect(0, 0, 400, 364)

    def current_container_rect(_area_key: WebHostAreaKey) -> WebTitlebarContainerRect:
        return container

    monkeypatch.setattr("nexus_web.host.window.titlebar_recovery._current_container_rect", current_container_rect)
    origin = WindowResizeOrigin(direction, 0, 0, rect, WebViewportSize(100, 80), record.scale_factor, None)
    dx, dy = direction
    event = WebHostPointerEvent(kind=WebHostPointerEventKind.MOVE, area_key=area, x=1000 * dx, y=1000 * dy)
    policy = web.window_size((100, 80), minimum=(60, 40), maximum=(400, 400), resizable=True)

    resized, _view = _constrained_geometry(origin, event, record, policy)

    assert resized == (WebWindowRect(16, 16, 155, 139) if dx < 0 else WebWindowRect(40, 50, 344, 234))
    restored, view = _constrained_geometry(origin, replace(event, x=0, y=0), record, policy)
    assert restored == rect and view == origin.viewport

    # A layout change while the pointer is down cannot shrink a window that
    # has already grown farther than the new bound with the same pointer delta.
    farther_event = replace(event, x=500 * dx, y=500 * dy)
    larger, larger_view = resized_geometry(
        origin, x=farther_event.x, y=farther_event.y, minimum=(60, 40), maximum=(400, 400)
    )
    larger_record = replace(record, rect=larger, viewport=larger_view)
    assert _constrained_geometry(origin, farther_event, larger_record, policy) == (larger, larger_view)


@pytest.mark.parametrize("scale", [1.0, 1.3125, 2.275])
@pytest.mark.parametrize("size", [1, 63, 64, 4096])
def test_resize_limits_use_viewport_and_host_rounding(scale: float, size: int) -> None:
    from nexus_web.contracts.window import WebWindowRect
    from nexus_web.host.input.pointer.resize import resized_geometry
    from nexus_web.host.input.pointer.types import WindowResizeOrigin
    from nexus_web.runtime.geometry import expected_web_window_pixel_size

    viewport = WebViewportSize(width=size, height=size)
    pixels = expected_web_window_pixel_size(viewport, scale)
    origin = WindowResizeOrigin(
        (-1, -1), 0, 0, WebWindowRect(20, 30, pixels.width, pixels.height), viewport, scale, None
    )
    rect, view = resized_geometry(origin, x=99999, y=-99999, minimum=(1, 1), maximum=(4096, 4096))
    assert view == WebViewportSize(1, 4096)
    assert rect.x + rect.width == 20 + pixels.width
    assert rect.y + rect.height == 30 + pixels.height
    rect, view = resized_geometry(origin, x=0, y=0, minimum=(1, 1), maximum=(4096, 4096))
    assert view == viewport and rect == origin.rect


def test_resize_policy_is_bound_to_session_and_removed_on_close(tmp_path: Path) -> None:
    _area, registry, _runtime, _state = _window(tmp_path)
    record = registry.list_records()[0]
    policy = web.window_size((100, 80), resizable=True)
    registry.set_resize_policy(record, policy)
    registry.bind_session(
        plugin_id=record.plugin_id, window_key=record.window_key, session_id="replacement", surface_id="new"
    )
    assert registry.resize_policy(registry.list_records()[0]) is None
    registry.close(plugin_id=record.plugin_id, window_key=record.window_key)
    assert not registry.resize_policies


def test_transparent_resize_border_respects_popup_and_locked_axis(tmp_path: Path) -> None:
    from nexus_web.contracts.interaction import WebHitSnapshot
    from nexus_web.contracts.window import WebWindowRect
    from nexus_web.host.input.pointer.hit import hit_test_web_host_pointer
    from nexus_web.host.input.pointer.types import WebHostPointerHit

    area, registry, runtime, _state = _window(tmp_path)
    record = registry.list_records()[0]
    session = runtime.sessions[0]
    session = replace(
        session,
        interaction=WebInteractionPolicy(transparent=True, hit_test=WebHitTestMode.VISIBLE),
        hit_snapshot=WebHitSnapshot(1, session.css_viewport_size, ()),
    )
    runtime.sessions = (session,)

    def hit(x: float, y: float) -> WebHostPointerHit | None:
        return hit_test_web_host_pointer(area_key=area, x=x, y=y, registry=registry, runtime=runtime)

    assert hit(1, 79) is None
    registry.set_resize_policy(
        record, web.window_size((100, 80), minimum=(100, 50), maximum=(100, 110), resizable=True)
    )
    border = hit(1, 79)
    assert border is not None and border.resize_direction == (0, 1)
    assert hit(1, 40) is None
    runtime.sessions = (replace(session, popup_rect=WebWindowRect(0, 0, 10, 10)),)
    popup = hit(1, 79)
    assert popup is not None and popup.resize_direction == (0, 0)


def test_middle_press_before_transparent_layout_keeps_blender_owner_until_release(tmp_path: Path) -> None:
    from nexus_web.contracts.interaction import WebHitShape, WebHitShapeKind, WebHitSnapshot

    area, registry, runtime, state = _window(tmp_path)
    session = replace(
        runtime.sessions[0],
        interaction=WebInteractionPolicy(
            transparent=True, hit_test=WebHitTestMode.VISIBLE, drag_region=WebDragRegionMode.NONE
        ),
    )
    runtime.sessions = (session,)

    def dispatch(kind: WebHostPointerEventKind) -> WebHostPointerDispatchResult:
        return _dispatch(
            kind,
            area_key=area,
            registry=registry,
            runtime=runtime,
            state=state,
            x=50,
            y=40,
            button=WEB_POINTER_BUTTON_MIDDLE,
        )

    assert dispatch(WebHostPointerEventKind.DOWN).passed_through
    runtime.sessions = (
        replace(
            session,
            hit_snapshot=WebHitSnapshot(
                1, WebViewportSize(101, 81), (WebHitShape(WebHitShapeKind.RECT, 20, 20, 60, 60),)
            ),
        ),
    )
    assert dispatch(WebHostPointerEventKind.MOVE).passed_through
    assert dispatch(WebHostPointerEventKind.UP).passed_through
    assert not runtime.pointer_commands
    assert not dispatch(WebHostPointerEventKind.DOWN).passed_through
    assert not dispatch(WebHostPointerEventKind.UP).passed_through
    assert len(runtime.pointer_commands) == 2
