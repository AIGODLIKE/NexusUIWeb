# pyright: reportUnusedFunction=false

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from nexus_web.backend.input.pointer import macos as macos_pointer
from nexus_web.host.draw_loop.event_pump import WebHostPumpResult
from nexus_web.host.input import cleanup as host_input_cleanup
from nexus_web.host.input.events import activation as event_activation
from nexus_web.host.input.events import backend as host_event_backend
from nexus_web.host.input.events import dispatch as host_event_dispatch
from nexus_web.host.input.events import pointer_adapter as host_events
from nexus_web.host.input.events.backend import WebHostEventAreaPoint, WebHostEventCallback
from nexus_web.host.input.pointer import (
    PointerDragPhase,
    PointerPressTransaction,
    PointerSequenceOwner,
    PointerSequenceOwnerKind,
    WebHostPointerEvent,
    WebHostPointerEventKind,
    WebHostPointerState,
)
from nexus_web.host.input.pointer.button_sampling import PointerButtonSample, sample_pointer_buttons
from nexus_web.host.input.pointer.coalescing import queue_latest_web_pointer_move
from nexus_web.host.window.registry import WebHostAreaKey
from nexus_web.runtime.input.protocol import (
    WEB_POINTER_BUTTON_LEFT,
    WEB_POINTER_BUTTON_RIGHT,
    WEB_POINTER_MODIFIER_SHIFT,
)
from qa.tests.runtime.host._host_fakes import _FakeEventBackend


@pytest.fixture(autouse=True)
def _reset_event_bridge_tokens() -> Iterator[None]:
    event_activation._active_event_bridge_token = None
    event_activation._failed_event_bridge_token = None
    host_events.clear_pointer_button_sample_cache()
    yield
    event_activation._active_event_bridge_token = None
    event_activation._failed_event_bridge_token = None
    host_events.clear_pointer_button_sample_cache()


def _captured_state(
    *,
    area_key: WebHostAreaKey | None = None,
    owner_kind: PointerSequenceOwnerKind = PointerSequenceOwnerKind.WEB,
) -> WebHostPointerState:
    return WebHostPointerState(
        active_owner=PointerSequenceOwner(
            kind=owner_kind,
            session_id="session",
            window_key=("plugin", "window"),
            area_key=area_key,
        ),
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=1,
                down_x=10.0,
                down_y=10.0,
                web_down_delivered=owner_kind == PointerSequenceOwnerKind.WEB,
            )
        },
        drag_phase=PointerDragPhase.DRAGGING
        if owner_kind == PointerSequenceOwnerKind.WINDOW_DRAG
        else PointerDragPhase.NONE,
    )


def test_event_bridge_requires_external_file_drop_and_rolls_back_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _FakeEventBackend(drop_install_error=RuntimeError("drop install failed"))

    def skip_required_resource_io(_token: event_activation.WebHostEventBridgeToken) -> None:
        return None

    monkeypatch.setattr(event_activation, "_install_required_resource_io", skip_required_resource_io)

    with pytest.raises(RuntimeError, match="drop install failed"):
        event_activation.install_web_host_event_bridge(backend=backend)

    assert backend.event_operator_installs == 1
    assert backend.event_operator_uninstalls == 1
    assert backend.drop_installs == 1
    assert backend.drop_uninstalls == 1
    assert event_activation.get_web_host_event_bridge_residual_token() is None


def test_event_bridge_uninstalls_operator_when_external_file_drop_uninstall_fails() -> None:
    backend = _FakeEventBackend(drop_uninstall_error=RuntimeError("drop uninstall failed"))
    token = event_activation.WebHostEventBridgeToken(
        backend=backend,
        event_operator_installed=True,
        external_file_drop_cleanup_pending=True,
    )
    state = host_events.get_web_host_pointer_state()
    state.active_owner = PointerSequenceOwner(kind=PointerSequenceOwnerKind.CONSUMED)
    state.active_presses[WEB_POINTER_BUTTON_LEFT] = PointerPressTransaction(
        click_count=1,
        down_x=10.0,
        down_y=10.0,
    )
    state.hover_session_id = "stale-session"

    with pytest.raises(RuntimeError, match="drop uninstall failed"):
        event_activation.uninstall_web_host_event_bridge(token)

    assert backend.drop_uninstalls == 1
    assert backend.event_operator_uninstalls == 1
    assert state.active_owner is None
    assert state.active_presses == {}
    assert state.hover_session_id is None
    assert token.external_file_drop_cleanup_pending is True
    assert token.event_operator_installed is False


def test_failed_event_bridge_uninstall_moves_active_token_to_retry_slot() -> None:
    backend = _FakeEventBackend(drop_uninstall_error=RuntimeError("drop uninstall failed"))
    token = event_activation.WebHostEventBridgeToken(
        backend=backend,
        external_file_drop_cleanup_pending=True,
    )
    event_activation._active_event_bridge_token = token

    with pytest.raises(RuntimeError, match="drop uninstall failed"):
        event_activation.uninstall_web_host_event_bridge(token)

    assert event_activation._active_event_bridge_token is None
    assert event_activation._failed_event_bridge_token is token
    assert event_activation.ensure_web_host_event_bridge_for_window(10) is False

    backend._drop_uninstall_error = None
    event_activation.uninstall_web_host_event_bridge(token)

    assert event_activation.get_web_host_event_bridge_residual_token() is None


def test_event_bridge_dialog_failure_rolls_back_wire_and_event_operator(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _FakeEventBackend()
    calls: list[str] = []
    monkeypatch.setattr(
        "nexus_web.host.resource_io.wire.install_resource_io_wire", lambda: calls.append("wire.install")
    )
    monkeypatch.setattr(
        "nexus_web.host.resource_io.wire.uninstall_resource_io_wire", lambda: calls.append("wire.uninstall")
    )
    monkeypatch.setattr("nexus_web.backend.install_resource_file_dialog", lambda: False)

    with pytest.raises(RuntimeError, match="resource file dialog failed to install"):
        event_activation.install_web_host_event_bridge(backend=backend)

    assert calls == ["wire.install", "wire.uninstall"]
    assert backend.event_operator_uninstalls == 1
    assert event_activation.get_web_host_event_bridge_residual_token() is None


def test_event_bridge_event_operator_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    backend = _FakeEventBackend()

    def fail_event_operator(_callback: WebHostEventCallback) -> bool:
        return False

    monkeypatch.setattr(backend, "install_event_operator", fail_event_operator)

    with pytest.raises(RuntimeError, match="event operator failed to install"):
        event_activation.install_web_host_event_bridge(backend=backend)

    assert backend.drop_installs == 0
    assert backend.event_operator_uninstalls == 1


def test_event_bridge_retains_failed_event_operator_install_cleanup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _FakeEventBackend()

    def fail_event_operator(_callback: WebHostEventCallback) -> bool:
        backend.event_operator_installs += 1
        raise RuntimeError("event install failed")

    def fail_event_cleanup() -> None:
        backend.event_operator_uninstalls += 1
        raise RuntimeError("event cleanup failed")

    monkeypatch.setattr(backend, "install_event_operator", fail_event_operator)
    monkeypatch.setattr(backend, "uninstall_event_operator", fail_event_cleanup)

    with pytest.raises(RuntimeError, match="event install failed"):
        event_activation.install_web_host_event_bridge(backend=backend)

    residual = event_activation.get_web_host_event_bridge_residual_token()
    assert residual is not None
    assert residual.event_operator_installed is True

    monkeypatch.setattr(backend, "uninstall_event_operator", lambda: None)
    event_activation.uninstall_web_host_event_bridge(residual)
    assert event_activation.get_web_host_event_bridge_residual_token() is None


def test_event_bridge_stop_records_operator_release_when_auxiliary_cleanup_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _FakeEventBackend()
    token = event_activation.WebHostEventBridgeToken(
        backend=backend,
        event_operator_installed=True,
    )

    def fail_layer_cleanup() -> None:
        raise RuntimeError("layer cleanup failed")

    monkeypatch.setattr(
        "nexus_web.host.window.layer_coordination.unpublish_web_layer_capability",
        fail_layer_cleanup,
    )

    with pytest.raises(RuntimeError, match="layer cleanup failed"):
        event_activation.stop_web_host_event_bridge(token)

    assert backend.event_operator_uninstalls == 1
    assert token.event_operator_installed is False


def test_event_bridge_file_load_refresh_rolls_back_partial_registration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backend = _FakeEventBackend(drop_install_error=RuntimeError("drop restore failed"))
    token = event_activation.WebHostEventBridgeToken(
        backend=backend,
        event_operator_installed=True,
        external_file_drop_cleanup_pending=True,
    )
    event_activation._active_event_bridge_token = token

    with pytest.raises(RuntimeError, match="drop restore failed"):
        event_activation.refresh_web_host_event_bridge_after_file_load()

    assert backend.event_operator_installs == 1
    assert backend.event_operator_uninstalls == 1
    assert backend.drop_installs == 1
    assert backend.drop_uninstalls == 1
    assert token.event_operator_installed is False
    assert token.external_file_drop_cleanup_pending is False
    assert event_activation.ensure_web_host_event_bridge_for_window(10) is False


def test_event_bridge_file_load_refresh_commits_complete_registration() -> None:
    backend = _FakeEventBackend()
    token = event_activation.WebHostEventBridgeToken(
        backend=backend,
        event_operator_installed=True,
        external_file_drop_cleanup_pending=True,
    )
    event_activation._active_event_bridge_token = token

    refreshed = event_activation.refresh_web_host_event_bridge_after_file_load()

    assert refreshed is token
    assert backend.event_operator_installs == 1
    assert backend.drop_installs == 1
    assert token.event_operator_installed is True
    assert token.external_file_drop_cleanup_pending is True
    assert event_activation.ensure_web_host_event_bridge_for_window(10) is True


def test_blender_backend_restores_layer_only_for_new_window_instance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    running: set[int] = set()
    restore_calls: list[bool] = []

    def ensure_event_operator(window_pointer: int) -> bool:
        running.add(window_pointer)
        return True

    def restore_declared_layer() -> bool:
        restore_calls.append(True)
        return True

    monkeypatch.setattr(
        "nexus_web.backend.web_host_event_operator_window_pointers",
        lambda: tuple(sorted(running)),
    )
    monkeypatch.setattr(
        "nexus_web.backend.ensure_web_host_event_operator",
        ensure_event_operator,
    )
    monkeypatch.setattr(
        "nexus_web.host.window.layer_coordination.restore_declared_layer_after_web_registration",
        restore_declared_layer,
    )
    backend = host_event_backend.BlenderWebHostEventBackend()

    assert backend.ensure_event_operator(10) is True
    assert backend.ensure_event_operator(10) is True
    assert backend.ensure_event_operator(20) is True

    assert restore_calls == [True, True]


@dataclass(frozen=True, slots=True)
class _FakeBlenderEvent:
    type: str
    value: str = ""
    mouse_region_x: float = 11.0
    mouse_region_y: float = 22.0
    mouse_x: float = 111.0
    mouse_y: float = 222.0
    mouse_prev_x: float = 100.0
    mouse_prev_y: float = 20.0
    shift: bool = False
    ctrl: bool = False
    alt: bool = False
    oskey: bool = False
    unicode: str = ""
    type_prev: str = ""
    value_prev: str = ""


def test_blender_backend_resolves_previous_point_only_for_motion(monkeypatch: pytest.MonkeyPatch) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    sampled_points: list[tuple[float, float]] = []

    def area_at_window_point(context: object, *, window_x: float, window_y: float) -> object:
        del context
        sampled_points.append((window_x, window_y))
        return SimpleNamespace(
            window_pointer=area_key.window_pointer,
            area_pointer=area_key.area_pointer,
            region_x=window_x - 10.0,
            region_y=window_y - 20.0,
            region_pointer=30,
            over_blocking_panel=(window_x, window_y) == (100.0, 20.0),
        )

    monkeypatch.setattr("nexus_web.backend.area_at_window_point", area_at_window_point)

    point = host_event_backend.BlenderWebHostEventBackend().area_point_from_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
    )

    assert point is not None
    assert point.area_key == area_key
    assert point.previous_area_key == area_key
    assert point.over_blocking_panel is False
    assert point.previous_over_blocking_panel is True
    assert sampled_points == [(100.0, 20.0), (111.0, 222.0)]

    sampled_points.clear()
    host_event_backend.BlenderWebHostEventBackend().area_point_from_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
    )

    assert sampled_points == [(111.0, 222.0)]


def test_blender_backend_does_not_fabricate_origin_when_event_has_no_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def context_area_key(_context: object) -> SimpleNamespace:
        return SimpleNamespace(window_pointer=10, area_pointer=20)

    monkeypatch.setattr(
        "nexus_web.backend.current_context_area_key",
        context_area_key,
    )

    point = host_event_backend.BlenderWebHostEventBackend().area_point_from_event(
        object(),
        SimpleNamespace(type="MOUSEMOVE", value="NOTHING"),
    )

    assert point is None


def test_blender_pointer_move_uses_area_coordinates(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    backend = _FakeEventBackend()
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=backend,
    )

    assert result == {"RUNNING_MODAL"}
    assert backend.redraw_requests == [WebHostAreaKey(window_pointer=10, area_pointer=20)]
    assert (captured_events[0].x, captured_events[0].y) == (101.0, 202.0)


@pytest.mark.parametrize("blender_owned", [False, True])
def test_hover_flood_only_resolves_latest_ordinary_move(monkeypatch: pytest.MonkeyPatch, blender_owned: bool) -> None:
    state = WebHostPointerState(
        active_owner=PointerSequenceOwner(kind=PointerSequenceOwnerKind.BLENDER) if blender_owned else None
    )
    backend = _FakeEventBackend()
    lookups: list[str] = []
    events: list[WebHostPointerEvent] = []
    original = backend.area_point_from_event

    def lookup(context: object, event: object) -> WebHostEventAreaPoint | None:
        lookups.append(str(getattr(event, "type", "")))
        return original(context, event)

    def dispatch(event: WebHostPointerEvent) -> object:
        events.append(event)
        return SimpleNamespace(passed_through=blender_owned, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch)
    monkeypatch.setattr(backend, "area_point_from_event", lookup)
    for _ in range(1000):
        assert host_event_dispatch.dispatch_web_host_blender_event(
            object(), _FakeBlenderEvent(type="INBETWEEN_MOUSEMOVE", value="NOTHING"), backend=backend
        ) == {"PASS_THROUGH"}
    assert lookups == []
    assert events == []
    host_event_dispatch.dispatch_web_host_blender_event(
        object(), _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"), backend=backend
    )
    assert lookups == ["MOUSEMOVE"]
    assert len(events) == 1


def test_hover_cursor_and_dispatch_share_the_same_hit_test(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.host.input import web_cursor
    from nexus_web.host.input.pointer import dispatch as pointer_dispatch

    calls: list[bool] = []

    def no_hit(**_kwargs: object) -> None:
        calls.append(True)

    def duplicate_hit(**_kwargs: object) -> None:
        raise AssertionError("The cursor already resolved this event's target.")

    monkeypatch.setattr(web_cursor, "hit_test_web_host_pointer", no_hit)
    monkeypatch.setattr(pointer_dispatch, "hit_test_web_host_pointer", duplicate_hit)
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(), _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"), backend=_FakeEventBackend()
    )
    assert result == {"PASS_THROUGH"}
    assert calls == [True]


def test_first_web_move_from_blender_panel_is_dual_delivered(monkeypatch: pytest.MonkeyPatch) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=object())

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    backend = _FakeEventBackend(
        previous_area_key=area_key,
        previous_over_blocking_panel=True,
    )
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=backend,
    )

    assert result == {"PASS_THROUGH"}
    assert len(captured_events) == 1
    assert captured_events[0].kind == WebHostPointerEventKind.MOVE
    assert backend.redraw_requests == [area_key]


def test_following_web_move_after_panel_entry_stays_consumed(monkeypatch: pytest.MonkeyPatch) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(
            previous_area_key=area_key,
            previous_over_blocking_panel=False,
        ),
    )

    assert result == {"RUNNING_MODAL"}


def test_coalesced_panel_entry_settles_on_next_plain_move(monkeypatch: pytest.MonkeyPatch) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = WebHostPointerState(last_area_key=area_key, last_over_blocking_panel=True)
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=object())

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    coalesced_result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="INBETWEEN_MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(
            previous_area_key=area_key,
            previous_over_blocking_panel=True,
        ),
    )

    assert coalesced_result == {"PASS_THROUGH"}
    assert captured_events == []

    plain_result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(
            previous_area_key=area_key,
            previous_over_blocking_panel=False,
        ),
    )

    assert plain_result == {"PASS_THROUGH"}
    assert state.pending_blender_ui_exit_area_key is None
    assert [event.kind for event in captured_events] == [
        WebHostPointerEventKind.MOVE,
    ]


def test_passthrough_panel_exit_does_not_leave_pending_state(monkeypatch: pytest.MonkeyPatch) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = WebHostPointerState(pending_blender_ui_exit_area_key=area_key)

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=True, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(
            previous_area_key=area_key,
            previous_over_blocking_panel=True,
        ),
    )

    assert result == {"PASS_THROUGH"}
    assert state.pending_blender_ui_exit_area_key is None


def test_pending_panel_exit_does_not_pass_through_click(monkeypatch: pytest.MonkeyPatch) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = WebHostPointerState(pending_blender_ui_exit_area_key=area_key)

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=_FakeEventBackend(),
    )

    assert result == {"RUNNING_MODAL"}
    assert state.pending_blender_ui_exit_area_key == area_key


def test_pending_panel_exit_waits_until_pointer_capture_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key)
    state.pending_blender_ui_exit_area_key = area_key

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    def pump_pointer_events(pointer_state: WebHostPointerState) -> int:
        del pointer_state
        return 0

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_events, "pump_pointer_webui_events_after_pointer_dispatch", pump_pointer_events)

    captured_result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(),
    )

    assert captured_result == {"RUNNING_MODAL"}
    assert state.pending_blender_ui_exit_area_key == area_key

    state.active_owner = None
    state.active_presses.clear()
    released_result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(),
    )

    assert released_result == {"PASS_THROUGH"}
    assert state.pending_blender_ui_exit_area_key is None


def test_panel_entry_from_another_area_stays_consumed(monkeypatch: pytest.MonkeyPatch) -> None:
    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(
            previous_area_key=WebHostAreaKey(window_pointer=10, area_pointer=30),
            previous_over_blocking_panel=True,
        ),
    )

    assert result == {"RUNNING_MODAL"}


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
def test_other_native_window_cannot_replace_captured_movement(
    monkeypatch: pytest.MonkeyPatch, owner_kind: PointerSequenceOwnerKind
) -> None:
    owner_area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=owner_area_key, owner_kind=owner_kind)
    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    backend = _FakeEventBackend()
    context = SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 10))
    event = _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING")
    assert host_event_dispatch.dispatch_web_host_blender_event(context, event, backend=backend) == {"RUNNING_MODAL"}
    pending = state.pending_web_move
    assert pending is not None
    context = SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 11))
    assert host_event_dispatch.dispatch_web_host_blender_event(context, event, backend=backend) == {"PASS_THROUGH"}
    assert state.pending_web_move is pending


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
def test_captured_move_is_coalesced_before_area_lookup(
    monkeypatch: pytest.MonkeyPatch,
    owner_kind: PointerSequenceOwnerKind,
) -> None:
    owner_area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    current_area_key = WebHostAreaKey(window_pointer=10, area_pointer=30)
    state = _captured_state(area_key=owner_area_key, owner_kind=owner_kind)
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=True, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    backend = _FakeEventBackend(event_area_key=current_area_key, owner_local_point=(40.0, 50.0))

    def unexpected_area_lookup(_context: object, _event: object) -> None:
        raise AssertionError("Captured raw movement must not resolve area geometry.")

    monkeypatch.setattr(backend, "area_point_from_event", unexpected_area_lookup)
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=backend,
    )

    assert result == {"RUNNING_MODAL"}
    assert captured_events == []
    assert state.pending_web_move is not None
    assert (state.pending_web_move.window_x, state.pending_web_move.window_y) == (111.0, 222.0)

    assert (
        host_events.flush_pending_web_pointer_move(object(), backend=backend, area_key=current_area_key, force=True)
        is None
    )
    assert captured_events == []

    host_events.flush_pending_web_pointer_move(
        object(),
        backend=_FakeEventBackend(owner_local_point=(40.0, 50.0)),
        force=True,
    )

    event = captured_events[0]
    assert event.area_key == owner_area_key
    assert (event.x, event.y) == (40.0, 50.0)
    assert (event.window_x, event.window_y) == (111.0, 222.0)
    assert (event.owner_x, event.owner_y) == (40.0, 50.0)


def test_captured_web_move_flush_uses_owner_area_from_window_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner_area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=owner_area_key)
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=True, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(
            event_area_point_missing=True,
            owner_local_point=(40.0, 50.0),
        ),
    )

    assert result == {"RUNNING_MODAL"}
    assert captured_events == []

    host_events.flush_pending_web_pointer_move(
        object(),
        backend=_FakeEventBackend(owner_local_point=(40.0, 50.0)),
        force=True,
    )

    event = captured_events[0]
    assert event.area_key == owner_area_key
    assert (event.window_x, event.window_y) == (111.0, 222.0)
    assert (event.owner_x, event.owner_y) == (40.0, 50.0)


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
def test_captured_move_slot_keeps_only_latest_coordinates(
    monkeypatch: pytest.MonkeyPatch,
    owner_kind: PointerSequenceOwnerKind,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key, owner_kind=owner_kind)
    captured_events: list[WebHostPointerEvent] = []
    backend = _FakeEventBackend(owner_local_point=(70.0, 80.0))

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(
        host_events,
        "dispatch_web_host_pointer_event",
        dispatch_pointer_event,
    )

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING", mouse_x=111.0, mouse_y=222.0),
        backend=backend,
    )
    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="INBETWEEN_MOUSEMOVE", value="NOTHING", mouse_x=333.0, mouse_y=444.0),
        backend=backend,
    )
    assert captured_events == []
    assert backend.redraw_requests == [area_key]
    assert state.pending_web_move is not None
    assert (state.pending_web_move.window_x, state.pending_web_move.window_y) == (333.0, 444.0)

    host_events.flush_pending_web_pointer_move(object(), backend=backend, force=True)

    assert len(captured_events) == 1
    assert (captured_events[0].window_x, captured_events[0].window_y) == (333.0, 444.0)
    assert state.pending_web_move is None


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
def test_captured_move_retries_redraw_after_gate_drop_without_spamming_once_accepted(
    monkeypatch: pytest.MonkeyPatch,
    owner_kind: PointerSequenceOwnerKind,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key, owner_kind=owner_kind)
    captured_events: list[WebHostPointerEvent] = []
    backend = _FakeEventBackend(owner_local_point=(70.0, 80.0))
    responses = iter((False, False, True, True))
    redraw_attempts: list[WebHostAreaKey] = []

    def request_redraw(key: WebHostAreaKey) -> bool:
        redraw_attempts.append(key)
        return next(responses)

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(backend, "request_area_redraw", request_redraw)
    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    for index, event_type in enumerate(("MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "INBETWEEN_MOUSEMOVE", "MOUSEMOVE")):
        host_event_dispatch.dispatch_web_host_blender_event(
            object(),
            _FakeBlenderEvent(type=event_type, value="NOTHING", mouse_x=100.0 + index, mouse_y=200.0 + index),
            backend=backend,
        )

    assert captured_events == []
    # Attempts 1 and 2 returned False (Gate 1 drop), attempt 3 returned True,
    # and move 4 did NOT spam request_area_redraw once accepted.
    assert redraw_attempts == [area_key, area_key, area_key]
    assert state.pending_web_move_redraw_requested is True
    assert state.pending_web_move is not None
    assert (state.pending_web_move.window_x, state.pending_web_move.window_y) == (103.0, 203.0)

    host_events.flush_pending_web_pointer_move(object(), backend=backend, force=True)
    assert state.pending_web_move is None
    assert state.pending_web_move_redraw_requested is False

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING", mouse_x=104.0, mouse_y=204.0),
        backend=backend,
    )
    assert redraw_attempts == [area_key, area_key, area_key, area_key]
    assert state.pending_web_move_redraw_requested is True


def test_captured_timer_retries_dropped_move_redraw_when_move_remains_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key, owner_kind=PointerSequenceOwnerKind.WEB)
    backend = _FakeEventBackend(owner_local_point=(70.0, 80.0))
    responses = iter((False, False, True))
    redraw_attempts: list[WebHostAreaKey] = []

    def request_redraw(key: WebHostAreaKey) -> bool:
        redraw_attempts.append(key)
        return next(responses)

    def recovery_not_due(_state: WebHostPointerState) -> bool:
        return False

    def no_webui_events(_state: WebHostPointerState) -> int:
        return 0

    monkeypatch.setattr(backend, "request_area_redraw", request_redraw)
    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr("nexus_web.host.input.pointer.scheduling.web_pointer_recovery_sample_due", recovery_not_due)
    monkeypatch.setattr(host_events, "_pump_pointer_sample_webui_events", no_webui_events)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING", mouse_x=111.0, mouse_y=222.0),
        backend=backend,
    )
    assert redraw_attempts == [area_key]
    assert state.pending_web_move_redraw_requested is False

    # First timer retry drops again, second timer retry succeeds, third does not spam.
    for _ in range(3):
        host_event_dispatch.dispatch_web_host_blender_event(
            object(),
            _FakeBlenderEvent(type="TIMER", value=""),
            backend=backend,
        )

    assert redraw_attempts == [area_key, area_key, area_key]
    assert state.pending_web_move_redraw_requested is True


@pytest.mark.parametrize(
    ("phase", "button"),
    [(PointerDragPhase.ARMED, WEB_POINTER_BUTTON_LEFT), (PointerDragPhase.NONE, WEB_POINTER_BUTTON_RIGHT)],
)
def test_window_move_coalescing_requires_active_left_drag(phase: PointerDragPhase, button: int) -> None:
    state = _captured_state(
        area_key=WebHostAreaKey(window_pointer=10, area_pointer=20), owner_kind=PointerSequenceOwnerKind.WINDOW_DRAG
    )
    state.drag_phase = phase
    state.active_presses = {button: state.active_presses[WEB_POINTER_BUTTON_LEFT]}

    queue_latest_web_pointer_move(state, window_x=100.0, window_y=200.0, modifiers=0)

    assert state.pending_web_move is None


def test_macos_native_release_recovers_blender_owned_pointer_sequence(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _captured_state(owner_kind=PointerSequenceOwnerKind.BLENDER)
    context = SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 10))
    backend = _FakeEventBackend()
    pressed = {0}

    def read_button(source: int, button: int) -> bool:
        assert source == 0
        return button in pressed

    monkeypatch.setattr(macos_pointer, "is_macos", lambda: True)
    monkeypatch.setattr(macos_pointer, "_quartz_button_state", lambda: read_button)
    monkeypatch.setattr(backend, "current_pressed_pointer_buttons", macos_pointer.current_macos_pressed_pointer_buttons)
    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)

    assert host_events._reconcile_pointer_state(context, backend=backend, use_cache=False) is None
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT
    pressed.clear()
    assert host_events._reconcile_pointer_state(context, backend=backend, use_cache=False) is not None
    assert state.physical_buttons == 0
    assert state.active_owner is None


@pytest.mark.parametrize("cursor_available", [True, False])
def test_lost_window_release_flushes_last_position_before_clearing_capture(
    monkeypatch: pytest.MonkeyPatch, cursor_available: bool
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key, owner_kind=PointerSequenceOwnerKind.WINDOW_DRAG)
    queue_latest_web_pointer_move(state, window_x=100.0, window_y=200.0, modifiers=0)
    context = SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 10))
    cursor = WebHostEventAreaPoint(area_key=area_key, x=300.0, y=400.0, window_x=300.0, window_y=400.0)
    backend = _FakeEventBackend(pressed_pointer_buttons=0, cursor_area_point=cursor if cursor_available else None)
    events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        assert state.active_owner is not None
        assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT
        events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    times = iter((100.0, 100.02))
    monkeypatch.setattr(host_events, "monotonic", lambda: next(times))

    assert host_events._reconcile_pointer_state(context, backend=backend, use_cache=False) is None
    assert events == []
    assert host_events._reconcile_pointer_state(context, backend=backend, use_cache=False) is not None

    assert len(events) == 1
    expected = (300.0, 400.0) if cursor_available else (100.0, 200.0)
    assert (events[0].window_x, events[0].window_y) == expected
    assert state.active_owner is None
    assert state.pending_web_move is None


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
@pytest.mark.parametrize("refresh_hz", [60.0, 120.0])
def test_captured_move_gate_keeps_display_phase_with_callback_jitter(
    monkeypatch: pytest.MonkeyPatch,
    owner_kind: PointerSequenceOwnerKind,
    refresh_hz: float,
) -> None:
    state = _captured_state(area_key=WebHostAreaKey(window_pointer=10, area_pointer=20), owner_kind=owner_kind)
    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    backend = _FakeEventBackend(owner_local_point=(70.0, 80.0))
    dispatched: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        dispatched.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(
        host_events,
        "dispatch_web_host_pointer_event",
        dispatch_pointer_event,
    )
    interval = 1.0 / refresh_hz
    now_values = iter((100.0, 100.0, 100.0 + interval - 0.0005, 100.0 + interval - 0.0005))
    monkeypatch.setattr("nexus_web.host.input.pointer.coalescing.monotonic", lambda: next(now_values))

    queue_latest_web_pointer_move(
        state,
        window_x=111.0,
        window_y=222.0,
        modifiers=0,
        received_monotonic=99.999,
    )
    host_events.flush_pending_web_pointer_move(object(), backend=backend, display_refresh_hz=refresh_hz)
    queue_latest_web_pointer_move(
        state,
        window_x=333.0,
        window_y=444.0,
        modifiers=0,
        received_monotonic=100.0 + interval - 0.0005,
    )
    host_events.flush_pending_web_pointer_move(object(), backend=backend, display_refresh_hz=refresh_hz)

    assert [(event.window_x, event.window_y) for event in dispatched] == [
        (111.0, 222.0),
        (333.0, 444.0),
    ]
    assert state.next_web_move_dispatch_monotonic == pytest.approx(100.0 + 2.0 * interval)


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
def test_wheel_flushes_latest_move_before_barrier_event(
    monkeypatch: pytest.MonkeyPatch, owner_kind: PointerSequenceOwnerKind
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key, owner_kind=owner_kind)
    captured_events: list[WebHostPointerEvent] = []
    backend = _FakeEventBackend(owner_local_point=(40.0, 50.0))

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    def ignore_pointer_pump(_state: WebHostPointerState) -> int:
        return 0

    monkeypatch.setattr(
        host_events,
        "pump_pointer_webui_events_after_pointer_dispatch",
        ignore_pointer_pump,
    )

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING", mouse_x=333.0, mouse_y=444.0),
        backend=backend,
    )
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="WHEELDOWNMOUSE"),
        backend=backend,
    )

    assert result == {"RUNNING_MODAL"}
    assert [event.kind for event in captured_events] == [
        WebHostPointerEventKind.MOVE,
        WebHostPointerEventKind.WHEEL,
    ]
    assert captured_events[0].delivery_barrier is True


def test_pointer_move_without_any_valid_coordinates_is_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", captured_events.append)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        SimpleNamespace(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(event_area_point_missing=True),
    )

    assert result == {"PASS_THROUGH"}
    assert captured_events == []


def test_pointer_release_without_coordinates_uses_last_valid_capture_point(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key)
    state.last_area_key = area_key
    state.last_x = 44.0
    state.last_y = 55.0
    state.last_window_x = 144.0
    state.last_window_y = 155.0
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=True, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        SimpleNamespace(type="LEFTMOUSE", value="RELEASE"),
        backend=_FakeEventBackend(event_area_point_missing=True),
    )

    assert [event.kind for event in captured_events] == [
        WebHostPointerEventKind.MOVE,
        WebHostPointerEventKind.UP,
    ]
    assert captured_events[0].delivery_barrier is True
    event = captured_events[-1]
    assert event.area_key == area_key
    assert (event.x, event.y) == (44.0, 55.0)
    assert (event.window_x, event.window_y) == (144.0, 155.0)


def test_pointer_release_outside_bindable_areas_keeps_last_window_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key)
    state.last_area_key = None
    state.last_x = 4.0
    state.last_y = 5.0
    state.last_window_x = 144.0
    state.last_window_y = 155.0
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=True, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        SimpleNamespace(type="LEFTMOUSE", value="RELEASE"),
        backend=_FakeEventBackend(
            event_area_point_missing=True,
            owner_local_point=(44.0, 55.0),
        ),
    )

    assert [event.kind for event in captured_events] == [
        WebHostPointerEventKind.MOVE,
        WebHostPointerEventKind.UP,
    ]
    event = captured_events[-1]
    assert event.area_key is None
    assert (event.window_x, event.window_y) == (144.0, 155.0)
    assert (event.owner_x, event.owner_y) == (44.0, 55.0)


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
@pytest.mark.parametrize("cursor_available", [True, False])
def test_captured_pointer_release_uses_latest_position_instead_of_event_zero(
    monkeypatch: pytest.MonkeyPatch,
    owner_kind: PointerSequenceOwnerKind,
    cursor_available: bool,
) -> None:
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key, owner_kind=owner_kind)
    state.last_area_key = area_key
    state.last_x, state.last_y = 10.0, 20.0
    state.last_window_x, state.last_window_y = 110.0, 120.0
    queue_latest_web_pointer_move(state, window_x=300.0, window_y=400.0, modifiers=0)
    captured_events: list[WebHostPointerEvent] = []
    cursor_point = WebHostEventAreaPoint(
        area_key=area_key,
        x=77.0,
        y=88.0,
        window_x=177.0,
        window_y=188.0,
    )

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=True, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(
            type="LEFTMOUSE",
            value="RELEASE",
            mouse_region_x=0.0,
            mouse_region_y=0.0,
            mouse_x=0.0,
            mouse_y=0.0,
        ),
        backend=_FakeEventBackend(
            cursor_area_point=cursor_point if cursor_available else None,
            owner_local_point=(77.0, 88.0) if cursor_available else (300.0, 400.0),
        ),
    )

    assert [event.kind for event in captured_events] == [
        WebHostPointerEventKind.MOVE,
        WebHostPointerEventKind.UP,
    ]
    event = captured_events[-1]
    assert (event.owner_x, event.owner_y) == ((77.0, 88.0) if cursor_available else (300.0, 400.0))
    assert (event.window_x, event.window_y) == ((177.0, 188.0) if cursor_available else (300.0, 400.0))
    assert state.pending_web_move is None


def test_blender_pointer_event_boosts_draw_loop_pump(monkeypatch: pytest.MonkeyPatch) -> None:
    boost_calls: list[bool] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_events, "boost_web_host_event_pump", lambda: boost_calls.append(True))

    backend = _FakeEventBackend()
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=backend,
    )

    assert result == {"RUNNING_MODAL"}
    assert backend.redraw_requests == [WebHostAreaKey(window_pointer=10, area_pointer=20)]
    assert boost_calls == [True]


def test_consumed_pointer_event_pumps_webui_readback_immediately(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _captured_state()
    pump_calls: list[tuple[str, ...] | None] = []
    retry_callbacks: list[Callable[[], float | None]] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=None)

    def pump_webui_events(*, session_ids: tuple[str, ...] | None = None) -> WebHostPumpResult:
        pump_calls.append(session_ids)
        return WebHostPumpResult(active_session_ids=session_ids or (), pumped_messages=1)

    def register_timer(callback: Callable[[], float | None], **kwargs: object) -> object:
        del kwargs
        retry_callbacks.append(callback)
        return object()

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_events, "_pump_web_host_events", pump_webui_events)
    monkeypatch.setattr(host_events, "_pointer_readback_retry_registered", False)
    monkeypatch.setattr("nexus_web.backend.register_timer", register_timer)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(),
    )

    assert result == {"RUNNING_MODAL"}
    assert pump_calls == [("session",)]
    assert retry_callbacks == []


def test_consumed_pointer_event_schedules_single_deferred_readback(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _captured_state()
    pump_calls: list[tuple[str, ...] | None] = []
    retry_callbacks: list[Callable[[], float | None]] = []
    timer_kwargs: list[dict[str, object]] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=None)

    def pump_webui_events(*, session_ids: tuple[str, ...] | None = None) -> WebHostPumpResult:
        pump_calls.append(session_ids)
        return WebHostPumpResult(active_session_ids=session_ids or (), pumped_messages=0)

    def register_timer(callback: Callable[[], float | None], **kwargs: object) -> object:
        retry_callbacks.append(callback)
        timer_kwargs.append(kwargs)
        return object()

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_events, "_pump_web_host_events", pump_webui_events)
    monkeypatch.setattr(host_events, "_pointer_readback_retry_registered", False)
    monkeypatch.setattr("nexus_web.backend.register_timer", register_timer)

    for _ in range(2):
        result = host_event_dispatch.dispatch_web_host_blender_event(
            object(),
            _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
            backend=_FakeEventBackend(),
        )
        assert result == {"RUNNING_MODAL"}

    assert pump_calls == [("session",), ("session",)]
    assert len(retry_callbacks) == 1
    assert len(timer_kwargs) == 1
    assert timer_kwargs[0]["first_interval"] == pytest.approx(0.001)
    assert timer_kwargs[0]["persistent"] is False
    callback = retry_callbacks[0]
    assert callable(callback)
    assert callback() is None
    assert pump_calls == [("session",), ("session",), ("session",)]
    assert host_events._pointer_readback_retry_registered is False


def test_blender_timer_passes_through_without_active_pointer_sampling(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []
    state = WebHostPointerState()

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    backend = _FakeEventBackend(
        cursor_area_point=WebHostEventAreaPoint(
            area_key=WebHostAreaKey(window_pointer=10, area_pointer=20),
            x=120.0,
            y=220.0,
        )
    )
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        SimpleNamespace(type="TIMER", value=""),
        backend=backend,
    )

    assert result == {"PASS_THROUGH"}
    assert captured_events == []
    assert backend.redraw_requests == []


@pytest.mark.parametrize("owner_kind", [PointerSequenceOwnerKind.WEB, PointerSequenceOwnerKind.WINDOW_DRAG])
def test_blender_timer_samples_cursor_during_pointer_capture(
    monkeypatch: pytest.MonkeyPatch, owner_kind: PointerSequenceOwnerKind
) -> None:
    captured_events: list[WebHostPointerEvent] = []
    pump_calls: list[tuple[str, ...] | None] = []
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key, owner_kind=owner_kind)
    state.last_area_key = area_key
    state.last_x = 101.0
    state.last_y = 202.0
    state.last_modifiers = WEB_POINTER_MODIFIER_SHIFT

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    def pump_webui_events(*, session_ids: tuple[str, ...] | None = None) -> WebHostPumpResult:
        pump_calls.append(session_ids)
        return WebHostPumpResult(active_session_ids=session_ids or (), pumped_messages=1)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_events, "_pump_web_host_events", pump_webui_events)

    backend = _FakeEventBackend(
        cursor_area_point=WebHostEventAreaPoint(
            area_key=area_key,
            x=130.0,
            y=240.0,
            window_x=130.0,
            window_y=240.0,
        )
    )
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        SimpleNamespace(type="TIMER", value=""),
        backend=backend,
    )

    assert result == {"RUNNING_MODAL"}
    assert captured_events == []
    assert state.pending_web_move is not None
    assert (state.pending_web_move.window_x, state.pending_web_move.window_y) == (130.0, 240.0)
    assert state.pending_web_move.modifiers == WEB_POINTER_MODIFIER_SHIFT
    assert backend.redraw_requests == [area_key]
    assert pump_calls == []


def test_blender_timer_drains_webui_events_for_unchanged_cursor_sample(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []
    pump_calls: list[tuple[str, ...] | None] = []
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    state = _captured_state(area_key=area_key)
    state.last_area_key = area_key
    state.last_x = 130.0
    state.last_y = 240.0

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    def pump_webui_events(*, session_ids: tuple[str, ...] | None = None) -> WebHostPumpResult:
        pump_calls.append(session_ids)
        return WebHostPumpResult(active_session_ids=session_ids or (), pumped_messages=1)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_events, "_pump_web_host_events", pump_webui_events)

    backend = _FakeEventBackend(
        cursor_area_point=WebHostEventAreaPoint(
            area_key=area_key,
            x=130.0,
            y=240.0,
        )
    )
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="TIMER"),
        backend=backend,
    )

    assert result == {"PASS_THROUGH"}
    assert captured_events == []
    assert backend.redraw_requests == []
    assert pump_calls == []


def test_blender_pointer_down_maps_button_and_area(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=_FakeEventBackend(),
    )

    event = captured_events[0]
    assert event.button == WEB_POINTER_BUTTON_LEFT
    assert event.area_key == WebHostAreaKey(window_pointer=10, area_pointer=20)
    assert (event.x, event.y) == (101.0, 202.0)


def test_blender_double_click_maps_to_two_click_down(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="DOUBLE_CLICK"),
        backend=_FakeEventBackend(),
    )

    assert captured_events[0].click_count == 2


def test_blender_pointer_event_carries_native_double_click_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    context = SimpleNamespace(
        preferences=SimpleNamespace(
            inputs=SimpleNamespace(mouse_double_click_time=425, drag_threshold_mouse=7),
            system=SimpleNamespace(ui_scale=1.5),
        ),
    )

    host_event_dispatch.dispatch_web_host_blender_event(
        context,
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=_FakeEventBackend(),
    )

    assert captured_events[0].event_time_ms is not None
    assert captured_events[0].double_click_time_ms == 425.0
    assert captured_events[0].double_click_distance == 10.5


def test_blender_wheel_and_trackpad_deltas_follow_helper_units(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=False, target=None)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="WHEELDOWNMOUSE"),
        backend=_FakeEventBackend(),
    )
    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="TRACKPADPAN", mouse_x=111.0, mouse_y=222.0, mouse_prev_x=100.0, mouse_prev_y=200.0),
        backend=_FakeEventBackend(),
    )

    assert (captured_events[0].delta_x, captured_events[0].delta_y) == (0, -120)
    assert (captured_events[1].delta_x, captured_events[1].delta_y) == (11, 22)


def test_wheel_clears_native_released_blender_owner_before_current_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = WebHostPointerState(
        active_owner=PointerSequenceOwner(kind=PointerSequenceOwnerKind.BLENDER),
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=1,
                down_x=0.0,
                down_y=0.0,
            )
        },
    )
    owners_seen: list[PointerSequenceOwner | None] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        owners_seen.append(state.active_owner)
        return SimpleNamespace(passed_through=False, target=object())

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    def pump_pointer_events(_state: WebHostPointerState) -> int:
        return 0

    monkeypatch.setattr(host_events, "pump_pointer_webui_events_after_pointer_dispatch", pump_pointer_events)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 10)),
        _FakeBlenderEvent(type="WHEELDOWNMOUSE"),
        backend=_FakeEventBackend(pressed_pointer_buttons=0),
    )

    assert result == {"RUNNING_MODAL"}
    assert owners_seen == [None]
    assert state.physical_buttons == 0


def test_wheel_preserves_blender_owner_while_native_button_remains_pressed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = PointerSequenceOwner(kind=PointerSequenceOwnerKind.BLENDER)
    state = WebHostPointerState(
        active_owner=owner,
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=1,
                down_x=0.0,
                down_y=0.0,
            )
        },
    )
    owners_seen: list[PointerSequenceOwner | None] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        owners_seen.append(state.active_owner)
        return SimpleNamespace(passed_through=True)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 10)),
        _FakeBlenderEvent(type="WHEELDOWNMOUSE"),
        backend=_FakeEventBackend(pressed_pointer_buttons=WEB_POINTER_BUTTON_LEFT),
    )

    assert result == {"PASS_THROUGH"}
    assert owners_seen == [owner]
    assert state.physical_buttons == WEB_POINTER_BUTTON_LEFT


@pytest.mark.parametrize("previous_value", ["RELEASE", "PRESS"])
def test_new_press_recovers_missed_blender_release_before_routing(
    monkeypatch: pytest.MonkeyPatch, previous_value: str
) -> None:
    state = _captured_state(owner_kind=PointerSequenceOwnerKind.BLENDER)
    context = SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 10))
    owners_seen: list[PointerSequenceOwner | None] = []
    owner = state.active_owner

    def dispatch_pointer_event(_event: WebHostPointerEvent) -> object:
        owners_seen.append(state.active_owner)
        return SimpleNamespace(passed_through=True)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    host_event_dispatch.dispatch_web_host_blender_event(
        context,
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS", type_prev="LEFTMOUSE", value_prev=previous_value),
        backend=_FakeEventBackend(pressed_pointer_buttons=WEB_POINTER_BUTTON_LEFT),
    )

    assert owners_seen == [None if previous_value == "RELEASE" else owner]


def test_real_up_protects_its_button_from_native_pre_reconciliation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = PointerSequenceOwner(kind=PointerSequenceOwnerKind.BLENDER)
    state = WebHostPointerState(
        active_owner=owner,
        active_presses={
            WEB_POINTER_BUTTON_LEFT: PointerPressTransaction(
                click_count=1,
                down_x=0.0,
                down_y=0.0,
            )
        },
    )
    buttons_seen: list[int] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        buttons_seen.append(state.physical_buttons)
        return SimpleNamespace(passed_through=True)

    monkeypatch.setattr(host_events, "get_web_host_pointer_state", lambda: state)
    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="RELEASE"),
        backend=_FakeEventBackend(pressed_pointer_buttons=0),
    )

    assert buttons_seen == [WEB_POINTER_BUTTON_LEFT]


def test_synthetic_release_requires_two_distinct_fresh_negative_samples() -> None:
    first = host_events._confirmed_pressed_pointer_buttons(
        WEB_POINTER_BUTTON_LEFT,
        sample=host_events._PointerButtonSample(
            window_pointer=10,
            sampled_at=1.0,
            buttons=0,
            fresh=True,
        ),
        protected_buttons=0,
        confirmation_buttons=WEB_POINTER_BUTTON_LEFT,
    )
    second = host_events._confirmed_pressed_pointer_buttons(
        WEB_POINTER_BUTTON_LEFT,
        sample=host_events._PointerButtonSample(
            window_pointer=10,
            sampled_at=2.0,
            buttons=0,
            fresh=True,
        ),
        protected_buttons=0,
        confirmation_buttons=WEB_POINTER_BUTTON_LEFT,
    )

    assert first == WEB_POINTER_BUTTON_LEFT
    assert second == 0


def test_cached_negative_sample_never_confirms_synthetic_release() -> None:
    first = host_events._confirmed_pressed_pointer_buttons(
        WEB_POINTER_BUTTON_LEFT,
        sample=host_events._PointerButtonSample(10, 1.0, 0, True),
        protected_buttons=0,
        confirmation_buttons=WEB_POINTER_BUTTON_LEFT,
    )
    cached = host_events._confirmed_pressed_pointer_buttons(
        WEB_POINTER_BUTTON_LEFT,
        sample=host_events._PointerButtonSample(10, 1.0, 0, False),
        protected_buttons=0,
        confirmation_buttons=WEB_POINTER_BUTTON_LEFT,
    )

    assert first == WEB_POINTER_BUTTON_LEFT
    assert cached == WEB_POINTER_BUTTON_LEFT


def test_unknown_or_pressed_sample_restarts_release_confirmation() -> None:
    def confirm(*, sampled_at: float, buttons: int | None) -> int | None:
        return host_events._confirmed_pressed_pointer_buttons(
            WEB_POINTER_BUTTON_LEFT,
            sample=host_events._PointerButtonSample(10, sampled_at, buttons, True),
            protected_buttons=0,
            confirmation_buttons=WEB_POINTER_BUTTON_LEFT,
        )

    assert confirm(sampled_at=1.0, buttons=0) == WEB_POINTER_BUTTON_LEFT
    assert confirm(sampled_at=2.0, buttons=None) is None
    assert confirm(sampled_at=3.0, buttons=0) == WEB_POINTER_BUTTON_LEFT
    assert confirm(sampled_at=4.0, buttons=WEB_POINTER_BUTTON_LEFT) == WEB_POINTER_BUTTON_LEFT
    assert confirm(sampled_at=5.0, buttons=0) == WEB_POINTER_BUTTON_LEFT
    assert confirm(sampled_at=6.0, buttons=0) == 0


def test_missing_window_pointer_never_reads_or_replaces_native_button_sample() -> None:
    cached = PointerButtonSample(
        window_pointer=10,
        sampled_at=1.0,
        buttons=WEB_POINTER_BUTTON_LEFT,
        fresh=True,
    )
    reads = 0

    def read_buttons() -> int:
        nonlocal reads
        reads += 1
        return 0

    sample, next_cache = sample_pointer_buttons(
        SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 0)),
        read_buttons=read_buttons,
        cached=cached,
        use_cache=False,
        sampled_at=2.0,
        cache_seconds=0.01,
    )

    assert sample == PointerButtonSample(window_pointer=0, sampled_at=2.0, buttons=None, fresh=False)
    assert next_cache is cached
    assert reads == 0


def test_blender_keyboard_event_passes_through_when_dispatch_passes_through(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_raw_types: list[str] = []

    def dispatch_keyboard_event(event: object) -> object:
        captured_raw_types.append(str(getattr(event, "raw_type", "")))
        return SimpleNamespace(passed_through=True)

    monkeypatch.setattr(host_event_dispatch, "dispatch_web_host_keyboard_event", dispatch_keyboard_event)

    backend = _FakeEventBackend()
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="TEXTINPUT", value="", unicode="字"),
        backend=backend,
    )

    assert result == {"PASS_THROUGH"}
    assert captured_raw_types == ["TEXTINPUT"]
    assert backend.redraw_requests == [WebHostAreaKey(window_pointer=10, area_pointer=20)]


def test_blender_window_deactivate_settles_all_input_and_passes_through(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flush_calls: list[bool] = []
    host_events._pointer_button_sample_cache = host_events._PointerButtonSample(
        window_pointer=10,
        sampled_at=1.0,
        buttons=WEB_POINTER_BUTTON_LEFT,
        fresh=True,
    )

    def flush_all() -> None:
        flush_calls.append(True)

    monkeypatch.setattr(host_input_cleanup, "deactivate_all_web_host_input", flush_all)

    backend = _FakeEventBackend()
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="WINDOW_DEACTIVATE", value="NOTHING"),
        backend=backend,
    )

    # The whole Blender window lost OS focus: every session's stuck-key state
    # is now unreliable, so this is a hard PASS_THROUGH (never consumed) that
    # still force-clears every tracked session, not just the focused one.
    assert result == {"PASS_THROUGH"}
    assert flush_calls == [True]
    assert backend.redraw_requests == []
    assert host_events._pointer_button_sample_cache is None


def test_blender_window_deactivate_tolerates_cleanup_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    state = host_events.get_web_host_pointer_state()
    state.active_owner = PointerSequenceOwner(kind=PointerSequenceOwnerKind.CONSUMED)
    state.active_presses[WEB_POINTER_BUTTON_LEFT] = PointerPressTransaction(
        click_count=1,
        down_x=10.0,
        down_y=10.0,
    )

    def fail_pointer_settlement(**_kwargs: object) -> object:
        raise RuntimeError("pointer settlement failed")

    monkeypatch.setattr(host_input_cleanup, "settle_active_web_host_pointer", fail_pointer_settlement)

    backend = _FakeEventBackend()
    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="WINDOW_DEACTIVATE", value="NOTHING"),
        backend=backend,
    )

    # A failed settlement must not cancel the modal operator, and the final
    # local reset still runs before the deactivate event passes through.
    assert result == {"PASS_THROUGH"}
    assert state.active_owner is None
    assert state.active_presses == {}


def test_blender_pointer_event_propagates_over_blocking_panel(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_events: list[WebHostPointerEvent] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        captured_events.append(event)
        return SimpleNamespace(passed_through=True)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=_FakeEventBackend(over_blocking_panel=True),
    )

    assert result == {"PASS_THROUGH"}
    assert captured_events[0].over_blocking_panel is True


def test_blender_pointer_down_hit_raises_web_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    raised: list[bool] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    def raise_layer() -> object:
        raised.append(True)
        return SimpleNamespace(success=True)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_event_dispatch, "ensure_web_layer_on_top", raise_layer)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=_FakeEventBackend(),
    )

    assert result == {"RUNNING_MODAL"}
    assert raised == [True]


def test_blender_pointer_move_does_not_raise_web_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    raised: list[bool] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    def raise_layer() -> object:
        raised.append(True)
        return SimpleNamespace(success=True)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_event_dispatch, "ensure_web_layer_on_top", raise_layer)

    host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=_FakeEventBackend(),
    )

    assert raised == []


def test_blender_pointer_down_passthrough_does_not_raise_web_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    raised: list[bool] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=True)

    def raise_layer() -> object:
        raised.append(True)
        return SimpleNamespace(success=True)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_event_dispatch, "ensure_web_layer_on_top", raise_layer)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=_FakeEventBackend(),
    )

    assert result == {"PASS_THROUGH"}
    assert raised == []


def test_blender_pointer_down_raise_failure_does_not_break_click(monkeypatch: pytest.MonkeyPatch) -> None:
    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    def raising_ensure() -> None:
        raise RuntimeError("layer raise failed")

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_event_dispatch, "ensure_web_layer_on_top", raising_ensure)

    result = host_event_dispatch.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=_FakeEventBackend(),
    )

    assert result == {"RUNNING_MODAL"}


def test_blender_pointer_non_left_press_hit_does_not_raise_web_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    raised: list[bool] = []

    def dispatch_pointer_event(event: WebHostPointerEvent) -> object:
        del event
        return SimpleNamespace(passed_through=False, target=object())

    def raise_layer() -> object:
        raised.append(True)
        return SimpleNamespace(success=True)

    monkeypatch.setattr(host_events, "dispatch_web_host_pointer_event", dispatch_pointer_event)
    monkeypatch.setattr(host_event_dispatch, "ensure_web_layer_on_top", raise_layer)

    for button_type in ("RIGHTMOUSE", "MIDDLEMOUSE"):
        result = host_event_dispatch.dispatch_web_host_blender_event(
            object(),
            _FakeBlenderEvent(type=button_type, value="PRESS"),
            backend=_FakeEventBackend(),
        )
        # A right/middle press over a Web window stays consumed but must NOT
        # re-front the whole layer — only a left press does, mirroring the Core
        # left-click contract.
        assert result == {"RUNNING_MODAL"}

    assert raised == []
