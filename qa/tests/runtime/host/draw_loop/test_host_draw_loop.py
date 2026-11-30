from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from nexus_web import web
from nexus_web.contracts.interaction import WebTextFocusSnapshot
from nexus_web.contracts.session import (
    WebFrameDrawResult,
    WebSessionInfo,
    WebSessionStatus,
)
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import (
    WebHostAreaKey,
    WebHostDrawLoopState,
    WebWindowRegistry,
    draw_web_host_area,
    get_web_host_pointer_state,
    open_web_window_session,
    plan_web_window_session,
    pump_web_host_events,
    raise_web_host_draw_layer,
    register_web_host_draw_loop,
    unregister_web_host_draw_loop,
)
from nexus_web.host import draw_loop as host_draw_loop
from nexus_web.host.draw_loop import event_pump as host_event_pump
from nexus_web.host.draw_loop import scheduler as host_pump_scheduler
from nexus_web.host.input.text_focus import sync_pumped_text_focus
from nexus_web.host.resource_io import operations as resource_operations
from nexus_web.host.window.area_lifecycle import reconcile_current_web_host_area_layout
from nexus_web.native.bridge_contract import RouteAReceiveStatus
from nexus_web.runtime.helper.frame_ready import HelperFrameReady
from qa.tests.runtime.host._host_fakes import (
    _draw_result,
    _FakeLoopBackend,
    _FakeLoopRuntime,
    _FakeVisibleRuntime,
    _session_from_request,
)


class _IMEBinding:
    def __init__(self) -> None:
        self.bind_calls: list[tuple[int, int]] = []
        self.unbind_calls = 0

    def bind_focus(self, *, blender_window_ptr: int, area_pointer: int) -> None:
        self.bind_calls.append((blender_window_ptr, area_pointer))

    def unbind_focus(self) -> None:
        self.unbind_calls += 1


class _ExplodingTextFocusRuntime:
    def get_session(self, session_id: str) -> WebSessionInfo | None:
        del session_id
        raise AssertionError("missing records must not read session state")


class _NoSessionPumpRuntime:
    def get_session(self, session_id: str) -> WebSessionInfo | None:
        del session_id
        raise AssertionError("an empty registry must not read session state")

    def pump_webui_messages(self, session_id: str) -> int:
        del session_id
        raise AssertionError("an empty registry must not pump messages")


class _FailingTextFocusRuntime:
    def get_session(self, session_id: str) -> WebSessionInfo | None:
        del session_id
        raise RuntimeError("session unavailable")


@pytest.fixture(autouse=True)
def stub_high_resolution_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        host_pump_scheduler._timer_resolution,
        "acquire_interactive_timer_resolution",
        lambda: True,
    )
    monkeypatch.setattr(
        host_pump_scheduler._timer_resolution,
        "release_interactive_timer_resolution",
        lambda: None,
    )


def test_sync_pumped_text_focus_returns_when_record_is_missing() -> None:
    sync_pumped_text_focus(WebWindowRegistry(), _ExplodingTextFocusRuntime(), "session-missing")


def test_event_pump_flushes_deferred_provider_transition_without_sessions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flushes: list[str] = []

    def flush_provider_transition() -> bool:
        flushes.append("flush")
        return True

    monkeypatch.setattr(
        resource_operations,
        "flush_resource_operation_provider_transition",
        flush_provider_transition,
    )

    result = host_event_pump.pump_web_host_events(
        registry=WebWindowRegistry(),
        runtime=_NoSessionPumpRuntime(),
    )

    assert result.active_session_ids == ()
    assert flushes == ["flush"]


def test_sync_pumped_text_focus_ignores_runtime_read_failure(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="focus",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="focus",
        session_id="session-focus",
        surface_id="surface-session-focus",
    )

    sync_pumped_text_focus(registry, _FailingTextFocusRuntime(), "session-focus")


def test_sync_pumped_text_focus_ignores_terminal_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    binding = _IMEBinding()
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="focus",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="focus",
        session_id="session-focus",
        surface_id="surface-session-focus",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-focus"),
        status=WebSessionStatus.CLOSED,
        text_focus=WebTextFocusSnapshot(version=1, focused=True, editable=True, element_tag="INPUT"),
    )
    runtime = _FakeLoopRuntime((session,))
    monkeypatch.setattr("nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding", lambda: binding)

    sync_pumped_text_focus(registry, runtime, "session-focus")

    assert binding.bind_calls == []
    assert binding.unbind_calls == 0


def test_open_web_window_session_registers_draw_loop_after_session_created(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-open",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    visible_runtime = _FakeVisibleRuntime()
    loop_runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-main"),))
    backend = _FakeLoopBackend(area_key=area_key)

    def ensure_event_bridge(window_pointer: int) -> bool:
        return window_pointer == 10

    monkeypatch.setattr(
        "nexus_web.host.window.visible_session.ensure_web_host_event_bridge_for_window",
        ensure_event_bridge,
    )
    monkeypatch.setattr(
        "nexus_web.host.window.visible_session.ensure_web_layer_on_top",
        lambda: SimpleNamespace(success=True),
    )

    result = open_web_window_session(
        plan,
        registry=registry,
        runtime=visible_runtime,
        loop_runtime=loop_runtime,
        loop_backend=backend,
    )

    assert result.session.session_id == "session-main"
    assert len(backend.draw_callbacks) == 1
    assert len(backend.timer_callbacks) == 1


def test_draw_web_host_area_draws_and_pumps_registered_target_area(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="draw",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="draw",
        session_id="session-draw",
        surface_id="surface-session-draw",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-draw"),))
    state = WebHostDrawLoopState()
    event_log: list[str] = []
    runtime.draw_event_log = event_log

    tick = draw_web_host_area(area_key=area_key, registry=registry, runtime=runtime, state=state)

    assert runtime.draw_calls == 1
    assert runtime.draw_session_calls == [("session-draw",)]
    assert runtime.pump_calls == ["session-draw"]
    assert event_log == ["pump", "draw"]
    assert tick.active_session_ids == ("session-draw",)
    assert tick.draw_result_count == 1
    assert tick.pumped_messages == 2
    assert tick.failed_draw is False
    assert state.interactive_pump_until > 0.0


def test_draw_web_host_area_retargets_existing_session_on_first_full_area_draw(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    original_area = WebHostAreaKey(window_pointer=10, area_pointer=20)
    fullscreen_area = WebHostAreaKey(window_pointer=10, area_pointer=40)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="draw-full-area",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=original_area,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="draw-full-area",
        session_id="session-draw-full-area",
        surface_id="surface-draw-full-area",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-draw-full-area"),))
    backend = _FakeLoopBackend(area_key=original_area)
    backend.area_space_pointers = {original_area: (101,)}
    reconcile_current_web_host_area_layout(registry=registry, backend=backend)

    backend.area_key = fullscreen_area
    backend.live_area_keys = (fullscreen_area,)
    backend.fullscreen_window_pointers = {10}
    backend.area_space_pointers = {fullscreen_area: (101,)}
    state = WebHostDrawLoopState()
    tick = draw_web_host_area(
        area_key=fullscreen_area,
        registry=registry,
        runtime=runtime,
        backend=backend,
        state=state,
    )

    record = registry.get(plugin_id="plugin.host", window_key="draw-full-area")
    assert record is not None and record.area_key == fullscreen_area
    assert tick.active_session_ids == ("session-draw-full-area",)
    assert runtime.draw_session_calls == [("session-draw-full-area",)]
    assert runtime.closed_session_ids == []

    backend.area_space_pointers = {fullscreen_area: (202,)}
    switched_tick = draw_web_host_area(
        area_key=fullscreen_area,
        registry=registry,
        runtime=runtime,
        backend=backend,
        state=state,
    )

    assert switched_tick.active_session_ids == ()
    assert runtime.draw_session_calls == [("session-draw-full-area",)]
    assert runtime.closed_session_ids == []


def test_draw_web_host_area_passes_display_refresh_to_runtime(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="draw-refresh",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="draw-refresh",
        session_id="session-draw-refresh",
        surface_id="surface-session-draw-refresh",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-draw-refresh"),))
    backend = _FakeLoopBackend(area_key=area_key)
    backend.display_refresh_hz = 60.0

    tick = draw_web_host_area(area_key=area_key, registry=registry, runtime=runtime, backend=backend)

    assert tick.failed_draw is False
    assert runtime.draw_display_refresh_calls == [60.0]


def test_draw_web_host_area_restores_alpha_blend_scope_when_draw_fails(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="draw-blend-fails",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="draw-blend-fails",
        session_id="session-draw-blend-fails",
        surface_id="surface-session-draw-blend-fails",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-draw-blend-fails"),))
    runtime.fail_draw = True
    backend = _FakeLoopBackend(area_key=area_key)
    event_log: list[str] = []
    backend.blend_event_log = event_log
    runtime.draw_event_log = event_log

    tick = draw_web_host_area(area_key=area_key, registry=registry, runtime=runtime, backend=backend)

    assert event_log == ["pump", "blend-enter", "draw", "blend-exit"]
    assert tick.failed_draw is True


def _native_receive_failure_result() -> WebFrameDrawResult:
    base: WebFrameDrawResult = _draw_result()
    return replace(
        base,
        ok=False,
        status=int(RouteAReceiveStatus.UNAVAILABLE),
        receive_status=int(RouteAReceiveStatus.UNAVAILABLE),
        message="slot_mach_not_started",
    )


def _cached_draw_without_new_frame_result() -> WebFrameDrawResult:
    base: WebFrameDrawResult = _draw_result()
    return replace(
        base,
        receive_status=int(RouteAReceiveStatus.FIRST_FRAME_PENDING),
        message="route_a_slot_cef_iosurface_draw_ok",
    )


def _draw_loop_case(
    tmp_path: Path,
    *,
    window_key: str,
    session_id: str,
    draw_result: WebFrameDrawResult,
) -> tuple[WebWindowRegistry, _FakeLoopRuntime, _FakeLoopBackend, WebHostAreaKey]:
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
    registry.bind_session(
        plugin_id="plugin.host",
        window_key=window_key,
        session_id=session_id,
        surface_id=f"surface-{session_id}",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id=session_id),))
    runtime.pump_message_count = 0
    runtime.draw_results = (draw_result,)
    backend = _FakeLoopBackend(area_key=area_key)
    return registry, runtime, backend, area_key


@pytest.mark.parametrize(
    "draw_result",
    [
        _native_receive_failure_result(),
        _cached_draw_without_new_frame_result(),
    ],
    ids=("native-failure", "cached-draw"),
)
def test_draw_web_host_area_does_not_redraw_without_new_native_frame(
    tmp_path: Path,
    draw_result: WebFrameDrawResult,
) -> None:
    registry, runtime, backend, area_key = _draw_loop_case(
        tmp_path,
        window_key="draw-no-new-frame",
        session_id="session-draw-no-new-frame",
        draw_result=draw_result,
    )

    tick = draw_web_host_area(area_key=area_key, registry=registry, runtime=runtime, backend=backend)

    assert tick.tagged_redraw is False
    assert backend.redraw_count == 0


@pytest.mark.parametrize(
    "draw_result",
    [
        _native_receive_failure_result(),
        _cached_draw_without_new_frame_result(),
    ],
    ids=("native-failure", "cached-draw"),
)
def test_draw_loop_timer_backs_off_without_new_native_frame(
    tmp_path: Path,
    draw_result: WebFrameDrawResult,
) -> None:
    registry, runtime, backend, _area_key = _draw_loop_case(
        tmp_path,
        window_key="loop-no-new-frame",
        session_id="session-loop-no-new-frame",
        draw_result=draw_result,
    )
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    backend.draw_callbacks[0]()
    interval = backend.timer_callbacks[0]()

    assert interval == 0.05


def test_rebuilding_registered_session_keeps_gpu_cleanup_drawing(tmp_path: Path) -> None:
    registry, runtime, backend, _area_key = _draw_loop_case(
        tmp_path,
        window_key="rebuilding",
        session_id="session-rebuilding",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    runtime.sessions = tuple(
        replace(session, status=WebSessionStatus.WAITING_CREATE_ACK) for session in runtime.sessions
    )
    runtime.lifecycle_draw_needed = True
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    backend.redraw_area_key_calls.clear()

    backend.timer_callbacks[0]()

    assert backend.redraw_area_key_calls == [None]
    assert state.timer_registered
    backend.draw_callbacks[0]()
    assert runtime.lifecycle_draw_advances == 1

    runtime.lifecycle_draw_needed = False
    backend.redraw_area_key_calls.clear()
    backend.timer_callbacks[0]()
    assert backend.redraw_area_key_calls == []


def test_draw_loop_timer_targets_redraw_for_published_frame(tmp_path: Path) -> None:
    registry, runtime, backend, area_key = _draw_loop_case(
        tmp_path,
        window_key="loop-frame-ready",
        session_id="session-loop-frame-ready",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    runtime.frame_ready_by_session["session-loop-frame-ready"] = HelperFrameReady(
        frame_sequence=7,
        helper_epoch=3,
    )
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    interval = backend.timer_callbacks[0]()

    assert interval == pytest.approx(host_pump_scheduler.INTERACTIVE_PUMP_INTERVAL_SECONDS)
    assert backend.redraw_area_key_calls[-1] == (area_key,)
    assert state.frame_ready_by_session["session-loop-frame-ready"].frame_sequence == 7


def test_draw_consumes_ready_frame_without_redrawing_old_texture(tmp_path: Path) -> None:
    registry, runtime, backend, area_key = _draw_loop_case(
        tmp_path,
        window_key="draw-consume-frame-ready",
        session_id="session-draw-consume-frame-ready",
        draw_result=replace(_draw_result(), fresh_frame=True, frame_sequence=7),
    )
    state = WebHostDrawLoopState(
        frame_ready_by_session={
            "session-draw-consume-frame-ready": host_event_pump.WebHostFrameReady(
                session_id="session-draw-consume-frame-ready",
                frame_sequence=7,
                helper_epoch=3,
            )
        },
        helper_epoch_by_session={"session-draw-consume-frame-ready": 3},
    )

    tick = draw_web_host_area(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        backend=backend,
        state=state,
    )

    assert tick.tagged_redraw is False
    assert state.frame_ready_by_session == {}
    assert state.last_consumed_frame_sequence_by_session["session-draw-consume-frame-ready"] == 7


def test_draw_result_keeps_its_session_when_an_earlier_session_is_skipped() -> None:
    first_session_id = "session-skipped"
    second_session_id = "session-drawn"
    state = WebHostDrawLoopState(
        frame_ready_by_session={
            first_session_id: host_event_pump.WebHostFrameReady(
                session_id=first_session_id,
                frame_sequence=3,
                helper_epoch=1,
            ),
            second_session_id: host_event_pump.WebHostFrameReady(
                session_id=second_session_id,
                frame_sequence=9,
                helper_epoch=1,
            ),
        }
    )

    host_draw_loop._runtime._consume_fresh_draw_results(
        state,
        ((second_session_id, replace(_draw_result(), fresh_frame=True, frame_sequence=9)),),
    )

    assert first_session_id not in state.last_consumed_frame_sequence_by_session
    assert state.frame_ready_by_session[first_session_id].frame_sequence == 3
    assert state.last_consumed_frame_sequence_by_session[second_session_id] == 9
    assert second_session_id not in state.frame_ready_by_session


def test_frame_ready_arriving_after_same_draw_is_not_redrawn(tmp_path: Path) -> None:
    registry, runtime, backend, area_key = _draw_loop_case(
        tmp_path,
        window_key="draw-frame-ready-race",
        session_id="session-draw-frame-ready-race",
        draw_result=replace(_draw_result(), fresh_frame=True, frame_sequence=9),
    )
    runtime.frame_ready_by_session["session-draw-frame-ready-race"] = HelperFrameReady(
        frame_sequence=9,
        helper_epoch=4,
    )
    state = WebHostDrawLoopState()

    tick = draw_web_host_area(
        area_key=area_key,
        registry=registry,
        runtime=runtime,
        backend=backend,
        state=state,
    )

    assert tick.tagged_redraw is False
    assert state.frame_ready_by_session == {}


def test_frame_ready_sequence_wrap_and_helper_epoch_reset() -> None:
    session_id = "session-wrap"
    state = WebHostDrawLoopState(
        last_consumed_frame_sequence_by_session={session_id: 0xFFFFFFFE},
        helper_epoch_by_session={session_id: 1},
    )
    wrapped = host_event_pump.WebHostFrameReady(
        session_id=session_id,
        frame_sequence=1,
        helper_epoch=1,
    )
    host_draw_loop._runtime._merge_frame_ready(
        state,
        host_event_pump.WebHostPumpResult(
            active_session_ids=(session_id,),
            pumped_messages=0,
            frame_ready=(wrapped,),
        ),
    )

    assert state.frame_ready_by_session[session_id] == wrapped

    restarted = replace(wrapped, frame_sequence=0, helper_epoch=2)
    host_draw_loop._runtime._merge_frame_ready(
        state,
        host_event_pump.WebHostPumpResult(
            active_session_ids=(session_id,),
            pumped_messages=0,
            frame_ready=(restarted,),
        ),
    )

    assert state.frame_ready_by_session[session_id] == restarted
    assert session_id not in state.last_consumed_frame_sequence_by_session


def test_draw_web_host_area_tags_redraw_for_active_animation_lease(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, runtime, backend, area_key = _draw_loop_case(
        tmp_path,
        window_key="draw-animation-lease",
        session_id="session-draw-animation-lease",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    state = WebHostDrawLoopState()
    host_draw_loop.request_web_host_animation_redraw_lease(
        session_id="session-draw-animation-lease",
        ttl_seconds=0.5,
        fps=60.0,
        state=state,
        now=10.0,
    )
    monkeypatch.setattr(host_draw_loop.time, "monotonic", lambda: 10.1)

    tick = draw_web_host_area(area_key=area_key, registry=registry, runtime=runtime, backend=backend, state=state)

    assert tick.tagged_redraw is True
    assert backend.redraw_area_key_calls == [(area_key,)]


def test_draw_loop_timer_keeps_animation_lease_targeted_and_fast(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    active_area = WebHostAreaKey(window_pointer=10, area_pointer=20)
    quiet_area = WebHostAreaKey(window_pointer=10, area_pointer=30)
    active_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-animation-active",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=active_area,
    )
    quiet_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-animation-quiet",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=quiet_area,
    )
    registry = WebWindowRegistry()
    registry.register(active_plan.record)
    registry.register(quiet_plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-animation-active",
        session_id="session-animation-active",
        surface_id="surface-session-animation-active",
    )
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-animation-quiet",
        session_id="session-animation-quiet",
        surface_id="surface-session-animation-quiet",
    )
    runtime = _FakeLoopRuntime(
        (
            _session_from_request(
                active_plan.session_request,
                session_id="session-animation-active",
                status=WebSessionStatus.RUNNING,
            ),
            _session_from_request(
                quiet_plan.session_request,
                session_id="session-animation-quiet",
                status=WebSessionStatus.RUNNING,
            ),
        )
    )
    runtime.pump_message_count = 0
    runtime.draw_results = (_cached_draw_without_new_frame_result(),)
    backend = _FakeLoopBackend()
    backend.live_area_keys = (active_area, quiet_area)
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    host_draw_loop.request_web_host_animation_redraw_lease(
        session_id="session-animation-active",
        ttl_seconds=0.5,
        fps=120.0,
        state=state,
        now=10.0,
    )
    monkeypatch.setattr(host_draw_loop.time, "monotonic", lambda: 10.1)

    interval = backend.timer_callbacks[0]()

    assert interval == pytest.approx(1.0 / 120.0)
    assert backend.redraw_area_key_calls[-1] == (active_area,)
    assert state.high_resolution_timer_active is True


def test_draw_loop_timer_returns_idle_after_animation_lease_expires(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, runtime, backend, _area_key = _draw_loop_case(
        tmp_path,
        window_key="loop-animation-expired",
        session_id="session-animation-expired",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    host_draw_loop.request_web_host_animation_redraw_lease(
        session_id="session-animation-expired",
        ttl_seconds=0.1,
        fps=60.0,
        state=state,
        now=10.0,
    )
    monkeypatch.setattr(host_draw_loop.time, "monotonic", lambda: 10.2)

    interval = backend.timer_callbacks[0]()

    assert interval == 0.05
    assert state.animation_redraw_leases == {}


def test_draw_loop_timer_drops_visual_activity_for_suspended_full_area_record(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, runtime, backend, original_area = _draw_loop_case(
        tmp_path,
        window_key="loop-animation-suspended",
        session_id="session-animation-suspended",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    runtime.pump_message_count = 0
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    host_draw_loop.request_web_host_animation_redraw_lease(
        session_id="session-animation-suspended",
        ttl_seconds=0.5,
        fps=120.0,
        state=state,
        now=10.0,
    )
    runtime.frame_ready_by_session["session-animation-suspended"] = HelperFrameReady(
        frame_sequence=9,
        helper_epoch=1,
    )
    fullscreen_area = WebHostAreaKey(window_pointer=original_area.window_pointer, area_pointer=40)
    backend.area_key = fullscreen_area
    backend.live_area_keys = (fullscreen_area,)
    backend.fullscreen_window_pointers = {original_area.window_pointer}
    backend.area_space_pointers = {fullscreen_area: (404,)}
    redraw_count = backend.redraw_count
    monkeypatch.setattr(host_draw_loop.time, "monotonic", lambda: 10.1)

    interval = backend.timer_callbacks[0]()

    assert interval == 0.05
    assert state.animation_redraw_leases == {}
    assert state.frame_ready_by_session == {}
    assert backend.redraw_count == redraw_count
    assert runtime.closed_session_ids == []


def test_fresh_draw_does_not_schedule_duplicate_redraw(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    active_area = WebHostAreaKey(window_pointer=10, area_pointer=20)
    quiet_area = WebHostAreaKey(window_pointer=10, area_pointer=30)
    active_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-active-area",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=active_area,
    )
    quiet_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-quiet-area",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=quiet_area,
    )
    registry = WebWindowRegistry()
    registry.register(active_plan.record)
    registry.register(quiet_plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-active-area",
        session_id="session-active-area",
        surface_id="surface-session-active-area",
    )
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-quiet-area",
        session_id="session-quiet-area",
        surface_id="surface-session-quiet-area",
    )
    runtime = _FakeLoopRuntime(
        (
            _session_from_request(active_plan.session_request, session_id="session-active-area"),
            _session_from_request(quiet_plan.session_request, session_id="session-quiet-area"),
        )
    )
    runtime.pump_message_count = 0
    backend = _FakeLoopBackend()
    backend.live_area_keys = (active_area, quiet_area)
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    runtime.draw_results = (_draw_result(),)
    active_tick = draw_web_host_area(
        area_key=active_area,
        registry=registry,
        runtime=runtime,
        backend=backend,
        state=state,
    )
    runtime.draw_results = (_cached_draw_without_new_frame_result(),)
    quiet_tick = draw_web_host_area(
        area_key=quiet_area,
        registry=registry,
        runtime=runtime,
        backend=backend,
        state=state,
    )

    assert active_tick.tagged_redraw is False
    assert quiet_tick.tagged_redraw is False
    assert backend.timer_callbacks[0]() == 0.05


def test_draw_loop_timer_returns_idle_when_all_areas_are_quiet(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    first_area = WebHostAreaKey(window_pointer=10, area_pointer=20)
    second_area = WebHostAreaKey(window_pointer=10, area_pointer=30)
    first_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-quiet-first",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=first_area,
    )
    second_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-quiet-second",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=second_area,
    )
    registry = WebWindowRegistry()
    registry.register(first_plan.record)
    registry.register(second_plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-quiet-first",
        session_id="session-quiet-first",
        surface_id="surface-session-quiet-first",
    )
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-quiet-second",
        session_id="session-quiet-second",
        surface_id="surface-session-quiet-second",
    )
    runtime = _FakeLoopRuntime(
        (
            _session_from_request(first_plan.session_request, session_id="session-quiet-first"),
            _session_from_request(second_plan.session_request, session_id="session-quiet-second"),
        )
    )
    runtime.pump_message_count = 0
    runtime.draw_results = (_cached_draw_without_new_frame_result(),)
    backend = _FakeLoopBackend()
    backend.live_area_keys = (first_area, second_area)
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    draw_web_host_area(area_key=first_area, registry=registry, runtime=runtime, backend=backend, state=state)
    draw_web_host_area(area_key=second_area, registry=registry, runtime=runtime, backend=backend, state=state)

    assert backend.timer_callbacks[0]() == 0.05


def test_draw_loop_timer_uses_fast_interval_during_interactive_boost(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, runtime, backend, _area_key = _draw_loop_case(
        tmp_path,
        window_key="loop-boost",
        session_id="session-loop-boost",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    host_draw_loop.boost_web_host_event_pump(state=state, now=10.0, duration_seconds=0.30)
    monkeypatch.setattr(host_draw_loop.time, "monotonic", lambda: 10.10)

    interval = backend.timer_callbacks[0]()

    assert interval == pytest.approx(host_pump_scheduler.INTERACTIVE_PUMP_INTERVAL_SECONDS)


def test_interactive_boost_scopes_high_resolution_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    acquisitions = 0
    releases = 0

    def acquire() -> bool:
        nonlocal acquisitions
        acquisitions += 1
        return True

    def release() -> None:
        nonlocal releases
        releases += 1

    monkeypatch.setattr(host_pump_scheduler._timer_resolution, "acquire_interactive_timer_resolution", acquire)
    monkeypatch.setattr(host_pump_scheduler._timer_resolution, "release_interactive_timer_resolution", release)
    state = WebHostDrawLoopState()

    host_draw_loop.boost_web_host_event_pump(state=state, now=10.0, duration_seconds=0.30)
    host_draw_loop.boost_web_host_event_pump(state=state, now=10.1, duration_seconds=0.30)

    assert acquisitions == 1
    assert releases == 0
    assert state.high_resolution_timer_active is True

    monkeypatch.setattr(host_pump_scheduler.time, "monotonic", lambda: 10.41)

    assert host_pump_scheduler.interactive_pump_active(state) is False
    assert releases == 1
    assert state.high_resolution_timer_active is False


def test_reset_pump_scheduler_state_releases_high_resolution_timer(monkeypatch: pytest.MonkeyPatch) -> None:
    releases = 0

    def release() -> None:
        nonlocal releases
        releases += 1

    monkeypatch.setattr(host_pump_scheduler._timer_resolution, "release_interactive_timer_resolution", release)
    state = WebHostDrawLoopState(high_resolution_timer_active=True)

    host_pump_scheduler.reset_pump_scheduler_state(state)

    assert releases == 1
    assert state.high_resolution_timer_active is False


def test_boost_web_host_event_pump_registers_one_frame_kick(tmp_path: Path) -> None:
    registry, runtime, backend, _area_key = _draw_loop_case(
        tmp_path,
        window_key="loop-boost-kick",
        session_id="session-loop-boost-kick",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    backend.draw_callbacks[0]()
    assert backend.timer_callbacks[0]() == 0.05
    pump_calls_before = len(runtime.pump_calls)
    runtime.pump_message_count = 2

    host_draw_loop.boost_web_host_event_pump(state=state, now=10.0, duration_seconds=0.30)

    assert state.pump_kick_registered is True
    assert len(backend.timer_callbacks) == 2
    assert backend.timer_first_intervals[1] == pytest.approx(0.0)
    assert backend.timer_persistent_flags[1] is False
    assert backend.timer_callbacks[1]() == pytest.approx(host_pump_scheduler.PUMP_KICK_INTERVAL_SECONDS)
    assert state.pump_kick_registered is True
    assert len(runtime.pump_calls) == pump_calls_before + 1


def test_pump_kick_does_not_redraw_for_non_frame_messages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, runtime, backend, _area_key = _draw_loop_case(
        tmp_path,
        window_key="loop-boost-redraw-throttle",
        session_id="session-loop-boost-redraw-throttle",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    backend.draw_callbacks[0]()
    runtime.pump_message_count = 2
    now = 10.0
    monkeypatch.setattr(host_draw_loop.time, "monotonic", lambda: now)

    host_draw_loop.boost_web_host_event_pump(state=state, now=now, duration_seconds=0.30)
    redraws_before = backend.redraw_count

    assert backend.timer_callbacks[1]() == pytest.approx(host_pump_scheduler.PUMP_KICK_INTERVAL_SECONDS)
    first_kick_redraws = backend.redraw_count
    now += host_pump_scheduler.PUMP_KICK_INTERVAL_SECONDS
    assert backend.timer_callbacks[1]() == pytest.approx(host_pump_scheduler.PUMP_KICK_INTERVAL_SECONDS)
    assert backend.redraw_count == first_kick_redraws
    now += host_pump_scheduler.INTERACTIVE_REDRAW_INTERVAL_SECONDS
    assert backend.timer_callbacks[1]() == pytest.approx(host_pump_scheduler.PUMP_KICK_INTERVAL_SECONDS)
    assert backend.redraw_count == first_kick_redraws
    assert first_kick_redraws == redraws_before


def test_draw_loop_timer_returns_to_idle_after_interactive_boost_expires(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, runtime, backend, _area_key = _draw_loop_case(
        tmp_path,
        window_key="loop-boost-expired",
        session_id="session-loop-boost-expired",
        draw_result=_cached_draw_without_new_frame_result(),
    )
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    host_draw_loop.boost_web_host_event_pump(state=state, now=10.0, duration_seconds=0.30)
    monkeypatch.setattr(host_draw_loop.time, "monotonic", lambda: 10.31)

    interval = backend.timer_callbacks[0]()

    assert interval == 0.05


def test_pump_web_host_events_skips_terminal_sessions_and_keeps_failures_isolated(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    registry = WebWindowRegistry()
    active_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="active",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    failed_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="failed",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    closed_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="closed",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    for plan, session_id in (
        (active_plan, "session-active"),
        (failed_plan, "session-failed"),
        (closed_plan, "session-closed"),
    ):
        registry.register(plan.record)
        registry.bind_session(
            plugin_id=plan.record.plugin_id,
            window_key=plan.record.window_key,
            session_id=session_id,
            surface_id=f"surface-{session_id}",
        )
    runtime = _FakeLoopRuntime(
        (
            _session_from_request(active_plan.session_request, session_id="session-active"),
            _session_from_request(failed_plan.session_request, session_id="session-failed"),
            _session_from_request(
                closed_plan.session_request,
                session_id="session-closed",
                status=WebSessionStatus.CLOSED,
            ),
        )
    )
    runtime.fail_pump_session_ids.add("session-failed")

    result = pump_web_host_events(registry=registry, runtime=runtime)

    assert runtime.pump_calls == ["session-active", "session-failed"]
    assert result.pumped_messages == 2
    assert result.failed_sessions == ("session-failed",)


def test_pump_web_host_events_syncs_editable_text_focus_to_platform_binding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="text-focus",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="text-focus",
        session_id="session-text-focus",
        surface_id="surface-session-text-focus",
    )
    registry.focus(plugin_id="plugin.host", window_key="text-focus")
    runtime = _FakeLoopRuntime(
        (
            replace(
                _session_from_request(plan.session_request, session_id="session-text-focus"),
                text_focus=WebTextFocusSnapshot(
                    version=3,
                    focused=True,
                    editable=True,
                    element_tag="INPUT",
                ),
            ),
        )
    )
    state = get_web_host_pointer_state()
    state.focused_session_id = "session-text-focus"
    state.focused_window_key = ("plugin.host", "text-focus")
    binding = _IMEBinding()
    monkeypatch.setattr(
        "nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding",
        lambda: binding,
    )

    result = pump_web_host_events(registry=registry, runtime=runtime)

    assert result.pumped_messages == 2
    assert binding.bind_calls == [(10, 20)]
    assert binding.unbind_calls == 0
    assert state.ime_session_id == "session-text-focus"
    assert state.ime_window_key == ("plugin.host", "text-focus")


def test_pump_web_host_events_releases_stale_text_focus_binding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="text-focus-stale",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="text-focus-stale",
        session_id="session-text-focus-stale",
        surface_id="surface-session-text-focus-stale",
    )
    registry.focus(plugin_id="plugin.host", window_key="text-focus-stale")
    runtime = _FakeLoopRuntime(
        (
            replace(
                _session_from_request(plan.session_request, session_id="session-text-focus-stale"),
                text_focus=None,
            ),
        )
    )
    state = get_web_host_pointer_state()
    state.focused_session_id = "session-text-focus-stale"
    state.focused_window_key = ("plugin.host", "text-focus-stale")
    state.ime_session_id = "session-text-focus-stale"
    state.ime_window_key = ("plugin.host", "text-focus-stale")
    binding = _IMEBinding()
    monkeypatch.setattr(
        "nexus_web.host.input.ime.platform_binding.get_web_host_ime_binding",
        lambda: binding,
    )

    result = pump_web_host_events(registry=registry, runtime=runtime)

    assert result.pumped_messages == 2
    assert binding.bind_calls == []
    assert binding.unbind_calls == 1
    assert state.ime_session_id is None
    assert state.ime_window_key is None


def test_register_web_host_draw_loop_registers_handler_timer_and_unregisters(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop",
        session_id="session-loop",
        surface_id="surface-session-loop",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-loop"),))
    backend = _FakeLoopBackend(area_key=area_key)
    state = WebHostDrawLoopState()

    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    assert state.draw_handlers == {"VIEW_3D": "draw-handler"}
    assert state.timer_registered is True
    assert len(backend.draw_callbacks) == 1
    assert len(backend.timer_callbacks) == 1
    backend.draw_callbacks[0]()
    assert runtime.draw_calls == 1
    assert runtime.draw_session_calls == [("session-loop",)]
    interval = backend.timer_callbacks[0]()
    assert interval == pytest.approx(host_pump_scheduler.INTERACTIVE_PUMP_INTERVAL_SECONDS)

    unregister_web_host_draw_loop(backend=backend, state=state)

    assert state.draw_handlers == {}
    assert state.timer_registered is False
    assert state.interactive_pump_until == 0.0
    assert backend.removed_handlers == [{"VIEW_3D": "draw-handler"}]
    assert backend.timer_callbacks == []


def test_raise_web_host_draw_layer_reregisters_handlers_on_top(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="raise",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="raise",
        session_id="session-raise",
        surface_id="surface-session-raise",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-raise"),))
    backend = _FakeLoopBackend(area_key=area_key)
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    assert len(backend.draw_callbacks) == 1

    raised = raise_web_host_draw_layer(backend=backend, state=state)

    assert raised is True
    # Delegated to the backend raise primitive: a fresh handler set is added on
    # top and the previous set is removed in one generation-stable step.
    assert len(backend.draw_callbacks) == 2
    assert backend.removed_handlers == [{"VIEW_3D": "draw-handler"}]
    assert state.draw_handlers == {"VIEW_3D": "draw-handler"}


def test_raise_web_host_draw_layer_is_noop_when_nothing_registered() -> None:
    backend = _FakeLoopBackend()
    state = WebHostDrawLoopState()

    assert raise_web_host_draw_layer(backend=backend, state=state) is False
    assert backend.draw_callbacks == []
    assert backend.removed_handlers == []


def test_raise_web_host_draw_layer_swallows_backend_failure(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="raise-fail",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="raise-fail",
        session_id="session-raise-fail",
        surface_id="surface-session-raise-fail",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-raise-fail"),))
    backend = _FakeLoopBackend(area_key=area_key)
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)
    previous_handlers = state.draw_handlers

    backend.fail_draw_registration = True
    raised = raise_web_host_draw_layer(backend=backend, state=state)

    # Best-effort: a backend failure during the re-register must be swallowed
    # (routed to the unified sink), return False, and leave the existing handlers
    # intact so the click that triggered the raise is never lost.
    assert raised is False
    assert state.draw_handlers == previous_handlers


def test_register_web_host_draw_loop_rolls_back_draw_handler_when_timer_registration_fails(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-timer-fail",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-timer-fail",
        session_id="session-timer-fail",
        surface_id="surface-session-timer-fail",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-timer-fail"),))
    backend = _FakeLoopBackend(area_key=area_key)
    backend.fail_timer_registration = True
    state = WebHostDrawLoopState()

    with pytest.raises(RuntimeError, match="timer registration failed"):
        register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    # The draw handler added before the failing timer step is rolled back and the
    # state returns to unregistered so a retry starts clean.
    assert backend.removed_handlers == [{"VIEW_3D": "draw-handler"}]
    assert state.draw_handlers == {}
    assert state.draw_callback is None
    assert state.timer_registered is False
    assert state.timer_callback is None


def test_register_web_host_draw_loop_rolls_back_handler_and_timer_when_redraw_fails(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-redraw-fail",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-redraw-fail",
        session_id="session-redraw-fail",
        surface_id="surface-session-redraw-fail",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-redraw-fail"),))
    backend = _FakeLoopBackend(area_key=area_key)
    backend.fail_redraw = True
    state = WebHostDrawLoopState()

    with pytest.raises(RuntimeError, match="redraw failed"):
        register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    # Redraw is the last registration step, so both the freshly added draw handler
    # and the freshly registered timer are rolled back.
    assert backend.removed_handlers == [{"VIEW_3D": "draw-handler"}]
    assert backend.timer_callbacks == []
    assert state.draw_handlers == {}
    assert state.timer_registered is False
    assert state.timer_callback is None


def test_unregister_web_host_draw_loop_swallows_timer_query_failure(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="loop-query-fail",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(plan.record)
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="loop-query-fail",
        session_id="session-query-fail",
        surface_id="surface-session-query-fail",
    )
    runtime = _FakeLoopRuntime((_session_from_request(plan.session_request, session_id="session-query-fail"),))
    backend = _FakeLoopBackend(area_key=area_key)
    state = WebHostDrawLoopState()
    register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry, state=state)

    backend.fail_timer_query = True
    unregister_web_host_draw_loop(backend=backend, state=state)

    # is_timer_registered raising must be swallowed (routed to the unified sink);
    # teardown still clears the loop state and removes the draw handler so the
    # timer flag can never re-enter lifecycle sync after teardown.
    assert backend.removed_handlers == [{"VIEW_3D": "draw-handler"}]
    assert state.draw_handlers == {}
    assert state.draw_callback is None
    assert state.timer_registered is False
    assert state.timer_callback is None
    # Best-effort: because the query failed we could not confirm the timer is
    # registered, so unregister_timer is skipped and the timer is left on the
    # backend. This is the only observable that separates "swallow and skip" from
    # "unregister unconditionally" (state fields are cleared either way).
    assert len(backend.timer_callbacks) == 1
