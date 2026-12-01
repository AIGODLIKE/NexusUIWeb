from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web import WebDragFeedback, WebDragPreview, WebDragState, WebDragTarget, WebOperationError, bind, web
from nexus_web.backend.viewport import drag_preview
from nexus_web.contracts.session import WebSessionRequest
from nexus_web.host import WebHostAreaKey, WebWindowRegistry, plan_web_window_session, sync_web_host_lifecycle
from nexus_web.host.drag import events, session, targets
from nexus_web.host.input import cleanup
from nexus_web.host.input.pointer.blender_events import WebHostEventAreaPoint
from nexus_web.host.input.pointer.state import get_web_host_pointer_state
from nexus_web.host.input.pointer.transactions import begin_pointer_sequence, quarantine_pointer_sequence
from nexus_web.host.input.pointer.types import (
    PointerSequenceOwner,
    PointerSequenceOwnerKind,
    WebHostPointerDispatchResult,
    WebHostPointerEventKind,
)
from nexus_web.host.window.registry import WebWindowRecord
from nexus_web.runtime.input.protocol import WEB_POINTER_BUTTON_LEFT
from qa.tests.runtime.host._host_fakes import (
    _FakeEventBackend,
    _FakeLoopBackend,
    _FakeLoopRuntime,
    _session_from_request,
)


class _Preview:
    def __init__(self, preview: WebDragPreview) -> None:
        self.closed = False
        self.draws = 0

    def close(self) -> None:
        assert not self.closed
        self.closed = True

    def draw(self, x: float, y: float, window_pointer: int) -> None:
        self.draws += 1


def _ignore_result(result: WebDragState, *, force: bool = True) -> None:
    pass


def _target_for_point(point: WebHostEventAreaPoint | None, record: WebWindowRecord) -> WebDragTarget | None:
    if point is None or point.area_key is None:
        return None
    return WebDragTarget(
        point.area_key.window_pointer,
        point.area_key.area_pointer,
        "VIEW_3D",
        point.x,
        point.y,
        region_pointer=point.region_pointer,
    )


@dataclass
class _Harness:
    store: session.DragStore
    record: WebWindowRecord
    backend: _FakeEventBackend
    context: SimpleNamespace
    request: WebSessionRequest

    def start(self, mode: str = "release") -> WebDragState:
        return session.begin_drag(
            client_instance_id="owner",
            plugin_id="drag.plugin",
            client_key="drag.client",
            window_key="main",
            preview=WebDragPreview("preview.png"),
            mode=mode,
        )

    def event(
        self, kind: str, value: str = "NOTHING", *, x: float | None = None, y: float | None = None
    ) -> set[str] | None:
        return events.dispatch_drag_event(
            self.context, SimpleNamespace(type=kind, value=value, mouse_x=x, mouse_y=y), backend=self.backend
        )

    def state(self, drag_id: str) -> WebDragState:
        result = session.drag_state("owner", drag_id)
        assert result is not None
        return result


@pytest.fixture
def harness(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Harness:
    from nexus_web.backend.viewport import area
    from nexus_web.host.window import visibility

    (tmp_path / "index.html").write_text("<html></html>")
    key = WebHostAreaKey(10, 20)
    plan = plan_web_window_session(
        plugin_id="drag.plugin",
        client_key="drag.client",
        window_key="main",
        spec=web.window(web.local_app("index.html"), size=web.window_size((200, 160))),
        default_root=tmp_path,
        area_key=key,
    )
    record = replace(plan.record, session_id="source")
    registry = WebWindowRegistry()
    registry.register(record)
    store = session.DragStore()
    backend = _FakeEventBackend(pressed_pointer_buttons=WEB_POINTER_BUTTON_LEFT)
    context = SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 10))
    backend._cursor_area_point = backend.area_point_from_event(context, SimpleNamespace())
    monkeypatch.setattr(session, "drag_store", lambda: store)
    monkeypatch.setattr(events, "drag_store", lambda: store)
    monkeypatch.setattr(session, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(visibility, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(session, "BlenderWebHostEventBackend", lambda: backend)
    monkeypatch.setattr(events, "BlenderWebHostEventBackend", lambda: backend)
    monkeypatch.setattr(session, "redraw", _ignore_result)
    monkeypatch.setattr(events, "redraw", _ignore_result)
    monkeypatch.setattr(drag_preview, "DragPreview", _Preview)
    monkeypatch.setattr(drag_preview, "current_context", lambda: context)
    monkeypatch.setattr(targets, "target_at", _target_for_point)
    monkeypatch.setattr(events, "target_at", targets.target_at)

    def live_area(*args: object, **kwargs: object) -> object:
        return object()

    def region_size(**kwargs: object) -> None:
        return None

    def over_header(event: object) -> bool:
        return False

    monkeypatch.setattr(area, "find_bindable_area_by_key", live_area)
    monkeypatch.setattr(area, "current_window_region_size_for_area", region_size)
    monkeypatch.setattr(drag_preview, "cursor_over_header", over_header)
    pointer = get_web_host_pointer_state()
    begin_pointer_sequence(
        pointer,
        owner=PointerSequenceOwner(PointerSequenceOwnerKind.WEB, "source", ("drag.plugin", "main"), key),
        button=WEB_POINTER_BUTTON_LEFT,
        click_count=1,
        down_x=20,
        down_y=20,
        web_down_delivered=True,
    )

    def settle() -> cleanup.WebHostInputCleanupResult:
        quarantine_pointer_sequence(pointer)
        return cleanup.WebHostInputCleanupResult(
            WebHostPointerDispatchResult(event_kind=WebHostPointerEventKind.CAPTURE_RELEASE)
        )

    monkeypatch.setattr(cleanup, "blur_all_web_host_input", settle)
    return _Harness(store, record, backend, context, plan.session_request)


@pytest.mark.parametrize("mode", ("release", "click"))
def test_drag_has_one_owner_and_one_terminal_result(harness: _Harness, mode: str) -> None:
    started = harness.start(mode)
    active = harness.store.active
    assert active is not None
    with pytest.raises(RuntimeError, match="already active"):
        harness.start(mode)
    assert session.cancel_drag("other", started.drag_id) is None
    assert session.drag_state("other", started.drag_id) is None
    assert harness.event("LEFTMOUSE", "RELEASE" if mode == "release" else "PRESS") == {"RUNNING_MODAL"}
    result = session.drag_state("owner", started.drag_id)
    assert result is not None and result.phase == "dropped" and result.target is not None
    assert harness.store.active is None and isinstance(active.preview, _Preview) and active.preview.closed
    assert harness.event("LEFTMOUSE", "RELEASE") is None
    assert session.cancel_drag("owner", started.drag_id) == result
    session.release_client("owner")
    assert session.drag_state("owner", started.drag_id) is None


def test_click_mode_does_not_drop_on_the_menu_release(harness: _Harness) -> None:
    started = harness.start("click")
    harness.event("LEFTMOUSE", "RELEASE")
    assert harness.state(started.drag_id).phase == "dragging"
    harness.event("LEFTMOUSE", "PRESS")
    owner = get_web_host_pointer_state().active_owner
    assert owner is not None and owner.kind == PointerSequenceOwnerKind.CONSUMED


def test_rejected_click_keeps_carrying_until_a_fresh_valid_target(harness: _Harness) -> None:
    allowed = False
    started = session.begin_drag(
        client_instance_id="owner",
        plugin_id="drag.plugin",
        client_key="drag.client",
        window_key="main",
        preview=WebDragPreview("preview.png"),
        mode="click",
        validate_target=lambda target: WebDragFeedback(allowed and target is not None, "placement"),
    )
    harness.event("LEFTMOUSE", "RELEASE")
    harness.event("LEFTMOUSE", "PRESS")
    assert harness.state(started.drag_id).phase == "dragging"
    harness.event("LEFTMOUSE", "RELEASE")
    allowed = True
    harness.event("LEFTMOUSE", "PRESS")
    assert harness.state(started.drag_id).phase == "dropped"


@pytest.mark.parametrize("auto_fit", [False, True])
def test_hidden_source_preserves_session_and_restores_without_release_leak(
    harness: _Harness,
    monkeypatch: pytest.MonkeyPatch,
    auto_fit: bool,
) -> None:
    from nexus_web.backend.viewport import draw
    from nexus_web.host.window.area_lifecycle import visible_web_host_records

    registry = session.get_web_window_registry()
    restored: list[str] = []
    if auto_fit:
        from nexus_web.host.window import display_scale

        registry.register(replace(harness.record, auto_display_scale=True), replace_existing=True)
        registry.set_resize_policy(registry.list_records()[0], web.window_size((200, 160), auto_fit=True))

        def fit(record: WebWindowRecord) -> WebWindowRecord:
            restored.append(record.session_id or "")
            assert registry.preferred_viewport(record).width == 200
            return record

        monkeypatch.setattr(display_scale, "restore_auto_fit_window", fit)

    def redraw_all(**kwargs: object) -> bool:
        return True

    monkeypatch.setattr(draw, "tag_bindable_redraw", redraw_all)
    started = session.begin_drag(
        client_instance_id="owner",
        plugin_id="drag.plugin",
        client_key="drag.client",
        window_key="main",
        preview=WebDragPreview("preview.png"),
        mode="click",
        hide_source=True,
    )
    assert visible_web_host_records(registry) == ()
    assert registry.list_records()[0].session_id == "source"
    harness.event("LEFTMOUSE", "RELEASE")
    assert harness.state(started.drag_id).phase == "dragging"
    harness.event("ESC", "PRESS")
    assert harness.state(started.drag_id).phase == "cancelled"
    assert visible_web_host_records(registry)[0].session_id == "source"
    assert not registry.list_records()[0].focused
    assert restored == (["source"] if auto_fit else [])
    assert harness.event("ESC", "RELEASE") == {"RUNNING_MODAL"}
    assert harness.event("ESC", "PRESS") is None
    started = session.begin_drag(
        client_instance_id="owner",
        plugin_id="drag.plugin",
        client_key="drag.client",
        window_key="main",
        preview=WebDragPreview("preview.png"),
        mode="click",
        hide_source=True,
    )
    harness.event("LEFTMOUSE", "PRESS")
    assert harness.state(started.drag_id).phase == "dropped"
    assert registry.list_records()[0].hidden
    assert harness.event("LEFTMOUSE", "RELEASE") == {"RUNNING_MODAL"}
    assert not get_web_host_pointer_state().active_presses
    assert get_web_host_pointer_state().active_owner is None

    runtime = _FakeLoopRuntime((_session_from_request(harness.request, session_id="source"),))
    backend = _FakeLoopBackend(area_key=harness.record.area_key)
    backend.live_area_keys = ()
    closed = sync_web_host_lifecycle(registry=registry, runtime=runtime, backend=backend)
    assert closed.closed_session_ids == ("source",)
    assert runtime.closed_session_ids == ["source"]
    assert registry.list_records() == ()


def test_lost_release_requires_two_fresh_samples(harness: _Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    times = iter((1.0, 2.0))
    monkeypatch.setattr(events, "monotonic", lambda: next(times))
    started = harness.start()
    harness.backend._pressed_pointer_buttons = 0
    harness.event("TIMER")
    assert harness.state(started.drag_id).phase == "dragging"
    harness.event("TIMER")
    assert harness.state(started.drag_id).phase == "dropped"
    assert not get_web_host_pointer_state().active_presses


@pytest.mark.parametrize("kind", ("ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"))
def test_cancel_never_reports_a_drop(harness: _Harness, kind: str) -> None:
    started = harness.start()
    harness.event(kind, "PRESS")
    result = session.drag_state("owner", started.drag_id)
    assert result is not None and result.phase == "cancelled"
    assert not session.sampling_active(10)


def test_source_close_releases_preview_and_other_close_does_not(harness: _Harness) -> None:
    started = harness.start()
    session.cancel_for_record(replace(harness.record, session_id="another"))
    assert session.sampling_active(10)
    session.cancel_for_record(harness.record)
    assert harness.state(started.drag_id).phase == "cancelled"


def test_leaving_window_does_not_reuse_last_valid_drop(harness: _Harness) -> None:
    started = harness.start()
    harness.backend._event_area_point_missing = True
    harness.event("LEFTMOUSE", "RELEASE")
    result = session.drag_state("owner", started.drag_id)
    assert result is not None and result.phase == "dropped" and result.target is None


def test_raw_move_burst_only_resolves_latest_position_at_draw(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = harness.start()
    calls: list[tuple[float, float]] = []
    forced: list[bool] = []

    def area_point(_context: object, event: object) -> WebHostEventAreaPoint:
        raw_x, raw_y = getattr(event, "mouse_x", None), getattr(event, "mouse_y", None)
        assert isinstance(raw_x, (int, float)) and isinstance(raw_y, (int, float))
        x, y = float(raw_x), float(raw_y)
        calls.append((x, y))
        return WebHostEventAreaPoint(WebHostAreaKey(10, 20), x, y, window_x=x, window_y=y)

    def record_redraw(_result: WebDragState, *, force: bool = True) -> None:
        forced.append(force)

    monkeypatch.setattr(harness.backend, "area_point_from_event", area_point)
    monkeypatch.setattr(events, "redraw", record_redraw)
    for index in range(1000):
        assert harness.event("INBETWEEN_MOUSEMOVE", x=float(index), y=float(index + 1)) == {"RUNNING_MODAL"}

    assert calls == []
    assert harness.backend.redraw_requests == [WebHostAreaKey(10, 20)]
    harness.event("TIMER")
    assert calls == []
    events.draw_drag_preview(WebHostAreaKey(11, 20))
    assert calls == []
    monkeypatch.setattr(
        drag_preview, "current_context", lambda: SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 11))
    )
    events.draw_drag_preview(WebHostAreaKey(10, 20))
    assert calls == []
    assert harness.store.active is not None and harness.store.active.pending_window_point == (999.0, 1000.0)
    monkeypatch.setattr(drag_preview, "current_context", lambda: harness.context)
    events.draw_drag_preview(WebHostAreaKey(10, 20))
    assert calls == [(999.0, 1000.0)]
    target = harness.state(started.drag_id).target
    assert target is not None and (target.x, target.y) == (999.0, 1000.0)
    assert forced == [False]
    events.draw_drag_preview(WebHostAreaKey(10, 20))
    assert calls == [(999.0, 1000.0)]


def test_throttled_redraw_recovers_latest_move_without_another_mouse_event(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = harness.start("click")
    gate_open = False
    scheduled: list[WebHostAreaKey] = []

    def request_redraw(key: WebHostAreaKey) -> None:
        if gate_open:
            scheduled.append(key)

    def area_point(_context: object, event: object) -> WebHostEventAreaPoint:
        x, y = getattr(event, "mouse_x", None), getattr(event, "mouse_y", None)
        assert isinstance(x, (int, float)) and isinstance(y, (int, float))
        return WebHostEventAreaPoint(WebHostAreaKey(10, 20), x, y)

    monkeypatch.setattr(harness.backend, "request_area_redraw", request_redraw)
    monkeypatch.setattr(harness.backend, "area_point_from_event", area_point)
    for index in range(1000):
        harness.event("MOUSEMOVE", x=float(index), y=float(index + 1))
    harness.event("TIMER")
    assert scheduled == []
    active = harness.store.active
    assert active is not None and active.pending_window_point == (999.0, 1000.0)
    gate_open = True
    harness.event("TIMER")
    assert scheduled == [WebHostAreaKey(10, 20)]
    events.draw_drag_preview(scheduled.pop())
    target = harness.state(started.drag_id).target
    assert target is not None and (target.x, target.y) == (999.0, 1000.0)
    assert active.pending_window_point is None and not active.redraw_pending
    assert isinstance(active.preview, _Preview) and active.preview.draws == 1


@pytest.mark.parametrize("mode", ("release", "click"))
def test_final_button_uses_its_fresh_position_before_a_pending_draw(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    started = harness.start(mode)
    calls: list[tuple[float, float]] = []

    def area_point(_context: object, event: object) -> WebHostEventAreaPoint:
        raw_x, raw_y = getattr(event, "mouse_x", None), getattr(event, "mouse_y", None)
        assert isinstance(raw_x, (int, float)) and isinstance(raw_y, (int, float))
        x, y = float(raw_x), float(raw_y)
        calls.append((x, y))
        return WebHostEventAreaPoint(WebHostAreaKey(10, 20), x, y, window_x=x, window_y=y)

    monkeypatch.setattr(harness.backend, "area_point_from_event", area_point)
    harness.event("MOUSEMOVE", x=100.0, y=200.0)
    harness.event("LEFTMOUSE", "RELEASE" if mode == "release" else "PRESS", x=300.0, y=400.0)
    result = harness.state(started.drag_id)
    assert result.phase == "dropped" and result.target is not None
    assert (result.target.x, result.target.y) == (300.0, 400.0)
    assert calls == [(300.0, 400.0)]


def test_preview_crosses_areas_without_replaying_old_area_coordinates(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = harness.start()
    redraws: list[tuple[int | None, bool]] = []

    def area_point(_context: object, event: object) -> WebHostEventAreaPoint:
        raw_x, raw_y = getattr(event, "mouse_x", None), getattr(event, "mouse_y", None)
        assert isinstance(raw_x, (int, float)) and isinstance(raw_y, (int, float))
        x, y = float(raw_x), float(raw_y)
        return WebHostEventAreaPoint(WebHostAreaKey(10, 30), x, y, window_x=x, window_y=y)

    def record_redraw(result: WebDragState, *, force: bool = True) -> None:
        redraws.append((None if result.target is None else result.target.area_pointer, force))

    monkeypatch.setattr(harness.backend, "area_point_from_event", area_point)
    monkeypatch.setattr(events, "redraw", record_redraw)
    harness.event("MOUSEMOVE", x=300.0, y=400.0)
    events.draw_drag_preview(WebHostAreaKey(10, 20))
    target = harness.state(started.drag_id).target
    assert target is not None and target.area_pointer == 30
    assert redraws == [(20, True), (30, True)]
    active = harness.store.active
    assert active is not None and isinstance(active.preview, _Preview) and active.preview.draws == 0
    events.draw_drag_preview(WebHostAreaKey(10, 30))
    assert active.preview.draws == 1 and not active.redraw_pending
    harness.event("MOUSEMOVE", x=330.0, y=440.0)
    events.draw_drag_preview(WebHostAreaKey(10, 30))
    assert redraws[-1] == (30, False)


def test_cancel_does_not_replay_queued_preview_movement(harness: _Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    started = harness.start()
    resolutions: list[object] = []

    def area_point(_context: object, event: object) -> None:
        resolutions.append(event)
        return None

    monkeypatch.setattr(harness.backend, "area_point_from_event", area_point)
    harness.event("MOUSEMOVE", x=100.0, y=200.0)
    harness.event("ESC", "PRESS")
    events.draw_drag_preview(WebHostAreaKey(10, 20))
    assert harness.state(started.drag_id).phase == "cancelled"
    assert resolutions == []


@pytest.mark.parametrize("event", ["draw", "press", "timer", "release", "sampled_release"])
def test_preview_projection_failure_cancels_and_releases_the_image(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch, event: str
) -> None:
    started = harness.start()
    active = harness.store.active
    assert active is not None and isinstance(active.preview, _Preview)
    errors: list[BaseException] = []

    def failed_projection(*_args: object) -> None:
        raise RuntimeError("Area disappeared during preview projection")

    def report(_category: str, exc: BaseException, _message: str, *, throttle_key: str) -> None:
        errors.append(exc)

    if event == "sampled_release":
        times = iter((1.0, 2.0))
        monkeypatch.setattr(events, "monotonic", lambda: next(times))
        harness.backend._pressed_pointer_buttons = 0
        harness.event("TIMER")
    monkeypatch.setattr(harness.backend, "area_point_from_event", failed_projection)
    monkeypatch.setattr(harness.backend, "current_cursor_area_point", failed_projection)
    monkeypatch.setattr(events, "ignore_exception", report)
    if event == "draw":
        harness.event("MOUSEMOVE", x=100.0, y=200.0)
        events.draw_drag_preview(WebHostAreaKey(10, 20))
    elif event in {"press", "release"}:
        harness.event("LEFTMOUSE", event.upper())
    else:
        active.last_move_at = 0
        harness.event("TIMER")
    assert harness.state(started.drag_id).phase == "cancelled"
    assert active.preview.closed and len(errors) == 1
    assert harness.store.active is None
    if event in {"release", "sampled_release"}:
        assert not get_web_host_pointer_state().active_presses


@pytest.mark.parametrize("refresh_hz", [60.0, 120.0])
def test_recovery_cursor_checks_follow_display_cadence(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch, refresh_hz: float
) -> None:
    harness.start("click")
    active = harness.store.active
    assert active is not None
    active.last_move_at = 100.0
    checks: list[object] = []
    interval = 1.0 / refresh_hz
    times = iter((100.0 + interval * 0.1, 100.0 + interval * 0.2, 100.0 + interval * 1.1, 100.0 + interval * 1.2))

    def current_point(context: object) -> WebHostEventAreaPoint | None:
        checks.append(context)
        return harness.backend._cursor_area_point

    def display_refresh(*, window_pointer: int | None = None) -> float:
        del window_pointer
        return refresh_hz

    monkeypatch.setattr(events, "monotonic", lambda: next(times))
    monkeypatch.setattr("nexus_web.backend.current_display_refresh_hz", display_refresh)
    monkeypatch.setattr(harness.backend, "current_cursor_area_point", current_point)
    for _ in range(4):
        harness.event("TIMER")
    assert len(checks) == 1


def test_delayed_start_cannot_copy_after_button_was_released(harness: _Harness) -> None:
    harness.backend._pressed_pointer_buttons = 0
    with pytest.raises(RuntimeError, match="already ended"):
        harness.start()
    assert harness.store.active is None


@pytest.mark.parametrize(
    "preview",
    (WebDragPreview("a", size=(0, 10)), WebDragPreview("a", opacity=float("nan")), WebDragPreview("a", opacity=2)),
)
def test_invalid_preview_is_rejected(preview: WebDragPreview) -> None:
    with pytest.raises(ValueError):
        session.validate_preview(preview)


def test_quad_view_draws_only_in_the_hit_region(harness: _Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    harness.backend._cursor_area_point = WebHostEventAreaPoint(WebHostAreaKey(10, 20), 50, 60, region_pointer=7)
    harness.start("click")
    active = harness.store.active
    assert active is not None and isinstance(active.preview, _Preview)
    monkeypatch.setattr(drag_preview, "current_region_pointer", lambda: 8)
    events.draw_drag_preview(WebHostAreaKey(10, 20))
    assert active.preview.draws == 0
    monkeypatch.setattr(drag_preview, "current_region_pointer", lambda: 7)
    events.draw_drag_preview(WebHostAreaKey(10, 20))
    assert active.preview.draws == 1


def test_changed_validation_redraws_without_pointer_movement(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = session.begin_drag(
        client_instance_id="owner",
        plugin_id="drag.plugin",
        client_key="drag.client",
        window_key="main",
        preview=WebDragPreview("preview.png"),
        mode="click",
        validate_target=lambda target: WebDragFeedback(False, "blocked"),
    )
    active = harness.store.active
    assert active is not None and active.feedback == WebDragFeedback(False, "blocked")
    active.validate_target = lambda target: WebDragFeedback(True, "ready")
    redraws: list[WebDragState] = []

    def redraw(result: WebDragState, *, force: bool = True) -> None:
        redraws.append(result)

    monkeypatch.setattr(events, "redraw", redraw)
    harness.event("LEFTMOUSE", "RELEASE")
    assert harness.state(started.drag_id).phase == "dragging"
    assert len(redraws) == 1 and active.feedback == WebDragFeedback(True, "ready")


def test_failed_start_restores_source_after_hiding_in_another_editor(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web.backend.viewport import draw

    registry = session.get_web_window_registry()
    harness.backend._cursor_area_point = WebHostEventAreaPoint(WebHostAreaKey(10, 30), 20, 30)
    redrawn: list[tuple[int, int]] = []

    def redraw(*, area_keys: tuple[tuple[int, int], ...] | None = None, force: bool = False) -> bool:
        redrawn.extend(area_keys or ())
        return True

    def invalid(target: WebDragTarget | None) -> WebDragFeedback:
        assert registry.list_records()[0].hidden
        raise ValueError("cannot validate")

    monkeypatch.setattr(draw, "tag_bindable_redraw", redraw)
    with pytest.raises(ValueError, match="cannot validate"):
        session.begin_drag(
            client_instance_id="owner",
            plugin_id="drag.plugin",
            client_key="drag.client",
            window_key="main",
            preview=WebDragPreview("preview.png"),
            mode="click",
            hide_source=True,
            validate_target=invalid,
        )
    assert (10, 20) in redrawn
    assert not registry.list_records()[0].hidden
    assert harness.store.active is None
    registry.set_hidden(harness.record, True)
    with pytest.raises(ValueError, match="visible"):
        harness.start("click")


class _PluginPlacementError(Exception):
    pass


@pytest.mark.parametrize("failure_at", ["start", "move", "click"])
@pytest.mark.parametrize("error_type", [ZeroDivisionError, _PluginPlacementError])
def test_plugin_validation_error_restores_source_and_allows_retry(
    harness: _Harness,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    failure_at: str,
    error_type: type[Exception],
) -> None:
    from qa.tests.contracts._app_fixtures import _use_web_app_state

    _use_web_app_state(monkeypatch, request)
    registry = session.get_web_window_registry()
    previews: list[_Preview] = []

    def load_preview(spec: WebDragPreview) -> _Preview:
        previews.append(_Preview(spec))
        return previews[-1]

    monkeypatch.setattr(drag_preview, "DragPreview", load_preview)
    plugin = bind(harness.record.plugin_id, client_key=harness.record.client_key)
    fail = failure_at == "start"

    def validate(_target: WebDragTarget | None) -> WebDragFeedback:
        assert registry.list_records()[0].hidden
        if fail:
            raise error_type("invalid placement calculation")
        return WebDragFeedback(True, "ready")

    def start() -> WebDragState:
        return plugin.begin_drag(
            "main", preview=WebDragPreview("preview.png"), mode="click", hide_source=True, validate_target=validate
        )

    if not fail:
        first = start()
        fail = True
        if failure_at == "move":
            harness.event("MOUSEMOVE", x=110.0, y=90.0)
            events.draw_drag_preview(WebHostAreaKey(10, 20))
        else:
            harness.event("LEFTMOUSE", "PRESS")
            assert harness.event("LEFTMOUSE", "RELEASE") == {"RUNNING_MODAL"}
        cancelled = plugin.drag_state(first.drag_id)
        assert cancelled is not None and (cancelled.phase, cancelled.reason) == ("cancelled", "validation_failed")
    else:
        with pytest.raises(WebOperationError):
            start()
    assert registry.list_records()[0].session_id == harness.record.session_id
    assert not registry.list_records()[0].hidden
    assert harness.store.active is None and len(previews) == 1 and previews[0].closed

    fail = False
    second = start()
    assert second.phase == "dragging" and not previews[1].closed
    harness.event("LEFTMOUSE", "PRESS")
    dropped = plugin.drag_state(second.drag_id)
    assert dropped is not None and dropped.phase == "dropped"
    assert previews[1].closed and harness.store.active is None
    plugin.dispose()


def test_validation_cannot_start_a_second_drag_or_outlive_its_client(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    from qa.tests.contracts._app_fixtures import _use_web_app_state

    _use_web_app_state(monkeypatch, request)
    plugin = bind(harness.record.plugin_id, client_key=harness.record.client_key)
    preview = WebDragPreview("preview.png")
    previews: list[_Preview] = []

    def validate(_target: WebDragTarget | None) -> WebDragFeedback:
        active = harness.store.active
        assert active is not None and isinstance(active.preview, _Preview)
        previews.append(active.preview)
        with pytest.raises(WebOperationError):
            plugin.begin_drag("main", preview=preview, mode="click")
        plugin.dispose()
        return WebDragFeedback(True)

    with pytest.raises(WebOperationError):
        plugin.begin_drag("main", preview=preview, mode="click", validate_target=validate)
    assert len(previews) == 1 and previews[0].closed and harness.store.active is None


def test_cancel_restores_visibility_even_if_resizing_the_window_fails(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web.host.window import visibility

    def fail_resize(_record: WebWindowRecord) -> WebWindowRecord:
        raise RuntimeError("resize failed")

    monkeypatch.setattr(visibility, "_fit_restore", fail_resize)
    first = session.begin_drag(
        client_instance_id="owner",
        plugin_id=harness.record.plugin_id,
        client_key=harness.record.client_key,
        window_key="main",
        preview=WebDragPreview("preview.png"),
        mode="click",
        hide_source=True,
    )
    with pytest.raises(RuntimeError, match="resize failed"):
        session.cancel_drag("owner", first.drag_id)
    assert not session.get_web_window_registry().list_records()[0].hidden
    second = harness.start("click")
    assert second.phase == "dragging"
    session.cancel_drag("owner", second.drag_id)


@pytest.mark.parametrize("region_target", (False, True))
def test_provider_keeps_legacy_drag_wire_shape(monkeypatch: pytest.MonkeyPatch, region_target: bool) -> None:
    from nexus_web.provider import codec, drag

    target = WebDragTarget(10, 20, "VIEW_3D", 40, 50, region_pointer=7)
    state = WebDragState("drag", "dropped", target)

    def client(_instance: str) -> object:
        return object()

    def drag_state(_instance: str, _drag: str) -> WebDragState:
        return state

    monkeypatch.setattr(drag, "require_provider_client", client)
    monkeypatch.setattr(session, "drag_state", drag_state)
    payload: dict[str, object] = {"client_instance_id": "owner", "drag_id": "drag"}
    if region_target:
        payload["region_target"] = True
    result = drag.dispatch_drag("drag_state", payload)
    assert result is not None and result.target is not None
    encoded = cast(tuple[object, ...], codec.encode_neutral(result.target))
    wire_fields = dict(cast(tuple[tuple[str, object], ...], encoded[2]))
    expected = {"window_pointer", "area_pointer", "area_type", "x", "y", "over_web", "window_key", "web_x", "web_y"}
    assert set(wire_fields) == expected | ({"region_pointer"} if region_target else set())
    assert codec.decode_neutral(encoded) == result.target
    assert state.target is target and target.region_pointer == 7
