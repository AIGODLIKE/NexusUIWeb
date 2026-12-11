from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Literal

import pytest

from nexus_web import web
from nexus_web.contracts.session import WebSessionStatus
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect, WebWindowSpec
from nexus_web.host import (
    WebHostAreaKey,
    WebHostPlacementRect,
    WebWindowRecord,
    WebWindowRegistry,
    plan_web_window_session,
)
from nexus_web.host.input.pointer import PointerSequenceOwner, PointerSequenceOwnerKind, WebHostPointerState
from nexus_web.host.window.placement import resolve_web_window_placement
from nexus_web.host.window.titlebar_recovery import (
    WebHostTitlebarRecoveryState,
    WebTitlebarContainerRect,
    _ObservedTitlebarEnvironment,
    _PendingTitlebarRecovery,
    ensure_web_host_titlebar_recovery_watcher,
    recover_record_titlebar_in_current_area,
    recover_resizable_window,
    recover_web_window_titlebar,
    sync_titlebar_recovery_windows,
    uninstall_web_host_titlebar_recovery_watcher,
)
from qa.tests.runtime.host._host_fakes import _FakeLoopRuntime, _session_from_request


@pytest.mark.parametrize(
    ("rect", "container", "expected_y"),
    (
        (WebWindowRect(x=20, y=30, width=300, height=200), WebTitlebarContainerRect(0, 0, 800, 600), 30),
        (WebWindowRect(x=20, y=8, width=300, height=720), WebTitlebarContainerRect(0, 0, 800, 600), -192),
        (WebWindowRect(x=20, y=-760, width=300, height=720), WebTitlebarContainerRect(0, 0, 800, 600), -648),
        (WebWindowRect(x=20, y=500, width=300, height=200), WebTitlebarContainerRect(10, 50, 800, 600), 378),
        (WebWindowRect(x=20, y=0, width=300, height=200), WebTitlebarContainerRect(0, 0, 800, 12), -194),
    ),
)
def test_recover_web_window_titlebar_translates_only_y(
    rect: WebWindowRect,
    container: WebTitlebarContainerRect,
    expected_y: int,
) -> None:
    recovered = recover_web_window_titlebar(rect, container_rect=container, padding=8)

    assert recovered == WebWindowRect(x=rect.x, y=expected_y, width=rect.width, height=rect.height)


def test_recovery_keeps_two_header_rows_inside_interactive_region() -> None:
    recovered = recover_web_window_titlebar(
        WebWindowRect(x=20, y=-760, width=300, height=720),
        container_rect=WebTitlebarContainerRect(0, 0, 800, 600),
        padding=8,
    )

    assert recovered.y + recovered.height == 72
    assert recovered.y + recovered.height - 8 == 64


def test_recovery_keeps_hard_clearance_below_interactive_region_top() -> None:
    recovered = recover_web_window_titlebar(
        WebWindowRect(x=20, y=500, width=300, height=200),
        container_rect=WebTitlebarContainerRect(0, 0, 800, 600),
        padding=8,
    )

    assert recovered.y + recovered.height == 528
    assert 600 - (recovered.y + recovered.height) == 72


def test_recovery_caps_visible_strip_to_small_window_height() -> None:
    recovered = recover_web_window_titlebar(
        WebWindowRect(x=20, y=-100, width=300, height=20),
        container_rect=WebTitlebarContainerRect(0, 0, 800, 600),
        padding=8,
    )

    assert recovered == WebWindowRect(x=20, y=8, width=300, height=20)


def test_oversized_resizable_window_keeps_visible_strip_in_fractional_container() -> None:
    recovered = recover_resizable_window(
        WebWindowRect(1000, 20, 100, 200),
        container_rect=WebTitlebarContainerRect(0.2, 0, 64.1, 600),
        scale_factor=1.0,
        padding=8,
    )

    assert recovered == WebWindowRect(1, 20, 100, 200)


def test_oversized_open_placement_keeps_top_inside_area() -> None:
    result = resolve_web_window_placement(
        container_rect=WebHostPlacementRect(0.0, 0.0, 800.0, 600.0),
        window_size=(320.0, 720.0),
        placement=web.window_placement("center", padding=8),
    )

    assert result.rect == WebWindowRect(x=240, y=-192, width=320, height=720)
    assert result.reason == "oversized"
    assert result.adjusted is True


def test_exact_oversized_open_records_recovered_manual_position() -> None:
    result = resolve_web_window_placement(
        container_rect=WebHostPlacementRect(0.0, 0.0, 800.0, 600.0),
        window_size=(320.0, 720.0),
        placement=web.window_position(25, 40, padding=8),
    )

    assert result.rect == WebWindowRect(x=25, y=-192, width=320, height=720)
    assert result.manual_position == (25.0, -192.0)


def test_horizontal_shift_keeps_existing_manual_position_semantics() -> None:
    result = resolve_web_window_placement(
        container_rect=WebHostPlacementRect(0.0, 0.0, 800.0, 600.0),
        window_size=(320.0, 200.0),
        placement=web.window_position(700, 100, padding=8),
    )

    assert result.rect == WebWindowRect(x=472, y=100, width=320, height=200)
    assert result.manual_position == (700.0, 100.0)


def test_overflow_none_preserves_exact_oversized_position() -> None:
    result = resolve_web_window_placement(
        container_rect=WebHostPlacementRect(0.0, 0.0, 800.0, 600.0),
        window_size=(320.0, 720.0),
        placement=web.window_position(25, 40, padding=8, overflow="none"),
    )

    assert result.rect == WebWindowRect(x=25, y=40, width=320, height=720)
    assert result.adjusted is False
    assert result.manual_position == (25.0, 40.0)


def _bound_record(
    tmp_path: Path,
    *,
    overflow: Literal["none", "shift"] = "shift",
    size: tuple[int, int] = (320, 720),
    position: tuple[int, int] = (40, 20),
) -> tuple[WebWindowRegistry, _FakeLoopRuntime, WebHostAreaKey]:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    placement = web.window_placement("center", overflow=overflow)
    plan = plan_web_window_session(
        plugin_id="plugin.recovery",
        client_key="client.recovery",
        window_key="main",
        spec=WebWindowSpec(
            app=web.local_app("index.html"),
            size=web.window_size(size),
            placement=placement,
        ),
        default_root=tmp_path,
        area_key=area_key,
        display_scale=1.0,
    )
    registry = WebWindowRegistry()
    rect = WebWindowRect(x=position[0], y=position[1], width=size[0], height=size[1])
    registry.register(replace(plan.record, rect=rect))
    registry.bind_session(
        plugin_id="plugin.recovery",
        window_key="main",
        session_id="session-recovery",
        surface_id="surface-recovery",
    )
    session = replace(
        _session_from_request(plan.session_request, session_id="session-recovery"),
        status=WebSessionStatus.RUNNING,
        rect=rect,
    )
    return registry, _FakeLoopRuntime((session,)), area_key


def test_current_area_recovery_uses_record_padding(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry, _runtime, _area_key = _bound_record(tmp_path)
    record = registry.get(plugin_id="plugin.recovery", window_key="main")
    assert record is not None

    def current_container_rect(_area_key: WebHostAreaKey) -> WebTitlebarContainerRect:
        return WebTitlebarContainerRect(0, 0, 800, 600)

    monkeypatch.setattr(
        "nexus_web.host.window.titlebar_recovery._current_container_rect",
        current_container_rect,
    )

    recovered = recover_record_titlebar_in_current_area(
        record,
        rect=WebWindowRect(x=90, y=120, width=320, height=720),
    )

    assert recovered == WebWindowRect(x=90, y=-192, width=320, height=720)


@pytest.mark.parametrize("resizable", [False, True])
def test_settled_area_change_recovers_once_without_resizing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    resizable: bool,
) -> None:
    registry, runtime, area_key = _bound_record(tmp_path, position=(680, 20))
    registry.set_resize_policy(registry.list_records()[0], web.window_size((320, 720), resizable=resizable))
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed_environments: dict[str, _ObservedTitlebarEnvironment] = {}
    geometry = WebSurfaceScreenGeometry(
        geometry_sequence=1,
        screen_left_px=10,
        screen_top_px=20,
        screen_right_px=330,
        screen_bottom_px=740,
        view_width_dip=320,
        view_height_dip=720,
        scale_factor=1.0,
    )

    def surface_geometry_for_record(_record: WebWindowRecord) -> WebSurfaceScreenGeometry:
        return geometry

    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        surface_geometry_for_record,
    )

    container_size = (1200, 800)

    def container_for_area(target: WebHostAreaKey) -> WebTitlebarContainerRect | None:
        if target != area_key:
            return None
        return WebTitlebarContainerRect(0, 0, *container_size)

    first = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.0,
    )
    container_size = (250, 600)
    second = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.5,
    )
    third = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=2.0,
    )
    record = registry.get(plugin_id="plugin.recovery", window_key="main")

    assert (first, second, third) == (0, 0, 1)
    expected = WebWindowRect(x=178 if resizable else 680, y=-192, width=320, height=720)
    assert runtime.geometry_updates == [("session-recovery", expected)]
    assert runtime.surface_geometry_updates == [("session-recovery", geometry)]
    assert record is not None
    assert record.rect == expected
    assert record.viewport.width == 320
    assert record.viewport.height == 720
    assert record.manual_position == (float(expected.x), -192.0)
    assert pending == {}


def test_first_area_observation_recovers_resize_handles_after_the_gesture_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, runtime, _area_key = _bound_record(tmp_path, size=(320, 200), position=(680, 20))
    record = registry.list_records()[0]
    registry.set_resize_policy(record, web.window_size((320, 200), resizable=True))
    pointer = WebHostPointerState(
        active_owner=PointerSequenceOwner(kind=PointerSequenceOwnerKind.WINDOW_RESIZE, session_id=record.session_id)
    )
    monkeypatch.setattr("nexus_web.host.input.pointer.get_web_host_pointer_state", lambda: pointer)
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed: dict[str, _ObservedTitlebarEnvironment] = {}

    def container_for_area(_key: WebHostAreaKey) -> WebTitlebarContainerRect:
        return WebTitlebarContainerRect(0, 0, 500, 600)

    def recover(now: float) -> int:
        return sync_titlebar_recovery_windows(
            registry=registry,
            container_for_area=container_for_area,
            geometry_port=runtime,
            pending=pending,
            observed_environments=observed,
            now_monotonic=now,
        )

    assert recover(1.0) == 0
    assert recover(2.0) == 0
    assert pointer.active_owner is not None
    pointer.active_owner = None
    assert recover(2.1) == 1
    assert runtime.geometry_updates == [("session-recovery", WebWindowRect(168, 20, 320, 200))]


def test_overflow_none_does_not_move_window_after_area_change(tmp_path: Path) -> None:
    registry, runtime, area_key = _bound_record(tmp_path, overflow="none")
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed_environments: dict[str, _ObservedTitlebarEnvironment] = {}
    container_height = 1000

    def container_for_area(target: WebHostAreaKey) -> WebTitlebarContainerRect | None:
        if target != area_key:
            return None
        return WebTitlebarContainerRect(0, 0, 1200, container_height)

    for now, height in ((1.0, 1000), (1.5, 400), (2.0, 400)):
        container_height = height
        updates = sync_titlebar_recovery_windows(
            registry=registry,
            container_for_area=container_for_area,
            geometry_port=runtime,
            pending=pending,
            observed_environments=observed_environments,
            now_monotonic=now,
        )
        assert updates == 0

    assert runtime.geometry_updates == []
    assert pending == {}
    assert observed_environments == {}


def test_area_growth_does_not_reposition_recovered_window(tmp_path: Path) -> None:
    registry, runtime, area_key = _bound_record(tmp_path, position=(40, -192))
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed_environments: dict[str, _ObservedTitlebarEnvironment] = {}
    container_height = 600

    def container_for_area(target: WebHostAreaKey) -> WebTitlebarContainerRect | None:
        if target != area_key:
            return None
        return WebTitlebarContainerRect(0, 0, 800, container_height)

    sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.0,
    )
    container_height = 1000
    updates = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.5,
    )

    assert updates == 0
    assert runtime.geometry_updates == []
    assert pending == {}


def test_unchanged_area_does_not_reposition_an_initial_top_window(tmp_path: Path) -> None:
    registry, runtime, area_key = _bound_record(tmp_path, size=(320, 200), position=(40, 392))
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed_environments: dict[str, _ObservedTitlebarEnvironment] = {}

    for now in (1.0, 1.5, 2.0):
        updates = sync_titlebar_recovery_windows(
            registry=registry,
            container_for_area=lambda target: WebTitlebarContainerRect(0, 0, 800, 600) if target == area_key else None,
            geometry_port=runtime,
            pending=pending,
            observed_environments=observed_environments,
            now_monotonic=now,
        )
        assert updates == 0

    assert runtime.geometry_updates == []
    assert pending == {}


def test_failed_recovery_is_retried_after_settle_delay(tmp_path: Path) -> None:
    registry, runtime, area_key = _bound_record(tmp_path)
    runtime.fail_geometry_session_ids.add("session-recovery")
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed_environments: dict[str, _ObservedTitlebarEnvironment] = {}
    container_height = 800

    def container_for_area(target: WebHostAreaKey) -> WebTitlebarContainerRect | None:
        if target != area_key:
            return None
        return WebTitlebarContainerRect(0, 0, 800, container_height)

    sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.0,
    )
    container_height = 600
    sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.5,
    )
    failed = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=2.0,
    )
    runtime.fail_geometry_session_ids.clear()
    retried = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=2.5,
    )

    assert (failed, retried) == (0, 1)
    assert pending == {}


def test_scale_change_triggers_recovery_with_unchanged_area(tmp_path: Path) -> None:
    registry, runtime, area_key = _bound_record(tmp_path)
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed_environments: dict[str, _ObservedTitlebarEnvironment] = {}

    first = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=lambda target: WebTitlebarContainerRect(0, 0, 800, 800) if target == area_key else None,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.0,
    )
    registry.update_geometry(
        plugin_id="plugin.recovery",
        window_key="main",
        rect=WebWindowRect(x=40, y=20, width=640, height=1440),
        viewport=WebViewportSize(width=320, height=720),
        pixel_size=WebBackingPixelSize(width=640, height=1440),
        scale_factor=2.0,
    )
    second = sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=lambda target: WebTitlebarContainerRect(0, 0, 800, 800) if target == area_key else None,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.5,
    )

    assert (first, second) == (0, 0)
    assert pending["session-recovery"].target_rect == WebWindowRect(x=40, y=-712, width=640, height=1440)


def test_temporarily_missing_area_keeps_last_trusted_baseline(tmp_path: Path) -> None:
    registry, runtime, area_key = _bound_record(tmp_path)
    pending: dict[str, _PendingTitlebarRecovery] = {}
    observed_environments: dict[str, _ObservedTitlebarEnvironment] = {}
    container: WebTitlebarContainerRect | None = WebTitlebarContainerRect(0, 0, 800, 800)

    def container_for_area(target: WebHostAreaKey) -> WebTitlebarContainerRect | None:
        return container if target == area_key else None

    sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.0,
    )
    container = None
    sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=1.5,
    )
    container = WebTitlebarContainerRect(0, 0, 800, 600)
    sync_titlebar_recovery_windows(
        registry=registry,
        container_for_area=container_for_area,
        geometry_port=runtime,
        pending=pending,
        observed_environments=observed_environments,
        now_monotonic=2.0,
    )

    assert pending["session-recovery"].target_rect == WebWindowRect(x=40, y=-192, width=320, height=720)


def test_watcher_install_is_idempotent_and_uninstall_clears_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    callbacks: list[Callable[[], float | None]] = []
    state = WebHostTitlebarRecoveryState()
    state.pending["stale"] = _PendingTitlebarRecovery(
        target_rect=WebWindowRect(x=0, y=0, width=10, height=10),
        first_seen_monotonic=1.0,
    )
    state.observed_environments["stale"] = _ObservedTitlebarEnvironment(
        container_rect=WebTitlebarContainerRect(0, 0, 10, 10),
        scale_factor=1.0,
    )

    def register_timer(
        callback: Callable[[], float | None],
        *,
        first_interval: float,
        persistent: bool,
    ) -> None:
        assert first_interval == 0.5
        assert persistent is False
        callbacks.append(callback)

    def is_timer_registered(callback: Callable[[], float | None]) -> bool:
        return callback in callbacks

    monkeypatch.setattr("nexus_web.backend.register_timer", register_timer)
    monkeypatch.setattr("nexus_web.backend.is_timer_registered", is_timer_registered)
    monkeypatch.setattr("nexus_web.backend.unregister_timer", callbacks.remove)

    ensure_web_host_titlebar_recovery_watcher(state=state)
    ensure_web_host_titlebar_recovery_watcher(state=state)

    assert len(callbacks) == 1
    assert state.timer_registered is True
    assert state.timer_callback is callbacks[0]

    uninstall_web_host_titlebar_recovery_watcher(state=state)

    assert callbacks == []
    assert state.timer_registered is False
    assert state.timer_callback is None
    assert state.pending == {}
    assert state.observed_environments == {}


@pytest.mark.parametrize("avoid", [None, True, False])
@pytest.mark.parametrize(("resizable", "auto_fit"), [(False, False), (False, True), (True, False), (True, True)])
def test_side_panel_policy_selects_window_bounds(
    monkeypatch: pytest.MonkeyPatch, avoid: bool | None, resizable: bool, auto_fit: bool
) -> None:
    from nexus_web.host.window.titlebar_recovery import resize_container_for_area

    area = WebHostAreaKey(10, 20)
    container = WebTitlebarContainerRect(0, 0, 800, 600)

    def panel_bounds(*, window_pointer: int, area_pointer: int) -> tuple[int, int]:
        assert (window_pointer, area_pointer) == (10, 20)
        return 100, 650

    monkeypatch.setattr("nexus_web.backend.viewport.area.window_side_panel_bounds_for_area", panel_bounds)
    policy = web.window_size((300, 200), resizable=resizable, auto_fit=auto_fit, avoid_side_panels=avoid)
    expected = (resizable or auto_fit) if avoid is None else avoid
    assert resize_container_for_area(area, container, policy) == (
        WebTitlebarContainerRect(100, 0, 550, 600) if expected else container
    )
