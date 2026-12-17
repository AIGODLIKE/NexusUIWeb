from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web import web
from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.interaction import (
    WebDragRect,
    WebDragRegionMode,
    WebDragSnapshot,
    WebHitShape,
    WebHitShapeKind,
    WebHitSnapshot,
    WebHitTestMode,
)
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.host import (
    WebHostAreaKey,
    WebHostPlacementRect,
    WebWindowRecord,
    WebWindowRegistry,
    plan_web_window_session,
)
from nexus_web.host.input.pointer.hit import hit_test_web_host_pointer
from nexus_web.host.window.area_lifecycle import (
    WebHostAreaLifecycleSnapshot,
    WebHostAreaLifecycleState,
    WebHostWindowLifecycleSnapshot,
    reconcile_web_host_area_layout,
)
from nexus_web.host.window.fill_layout import (
    WebHostFillLayoutState,
    fill_window_geometry,
    flush_dirty_fill_windows,
    observe_fill_windows_in_draw,
)
from nexus_web.host.window.session_plan import fit_web_window_plan
from nexus_web.host.window.titlebar_recovery import (
    WebHostTitlebarRecoveryState,
    WebTitlebarContainerRect,
    sync_titlebar_recovery_windows,
)
from nexus_web.runtime.input.router import WebPointerOwner
from qa.tests.runtime.host._host_fakes import _session_from_request

_DEFAULT_AREA_KEY = WebHostAreaKey(10, 100)
_DEFAULT_CONTAINER = WebHostPlacementRect(0.0, 0.0, 1200.0, 800.0)


def _helper_running_info() -> WebHelperProcessInfo:
    return WebHelperProcessInfo(
        status=WebHelperStatus.RUNNING,
        pid=1234,
        executable=None,
        working_dir=None,
        data_root=None,
        started_at_monotonic=None,
        last_exit_code=None,
        restart_count=0,
        message="ok",
    )


def _noop_args(*_args: object, **_kwargs: object) -> None:
    return None


def _noop_record(_record: object) -> None:
    return None


class _FakeFillGeometryPort:
    def __init__(self, session: WebSessionInfo, *, defer_ack: bool = False) -> None:
        self.session = session
        self.defer_ack = defer_ack
        self.updates: list[tuple[WebWindowRect, WebViewportSize, WebBackingPixelSize, float]] = []
        self.pending_callbacks: list[tuple[WebSessionInfo, Callable[[WebSessionInfo], None]]] = []
        self.synced_geometries: list[WebSurfaceScreenGeometry] = []

    def update_visible_session_geometry(
        self,
        session_id: str,
        *,
        rect: WebWindowRect,
        css_viewport_size: WebViewportSize,
        pixel_size: WebBackingPixelSize,
        scale_factor: float,
        on_resize_applied: Callable[[WebSessionInfo], None] | None = None,
    ) -> WebSessionInfo:
        assert session_id == self.session.session_id
        self.updates.append((rect, css_viewport_size, pixel_size, scale_factor))
        next_session = replace(
            self.session,
            rect=rect,
            css_viewport_size=css_viewport_size,
            pixel_size=pixel_size,
            scale_factor=scale_factor,
            status=WebSessionStatus.RUNNING,
        )
        if self.defer_ack and on_resize_applied is not None:
            self.pending_callbacks.append((next_session, on_resize_applied))
            return self.session
        self.session = next_session
        return next_session

    def acknowledge_last(self) -> None:
        next_session, callback = self.pending_callbacks.pop()
        self.session = next_session
        callback(next_session)

    def sync_visible_session_surface_geometry(
        self,
        session_id: str,
        geometry: WebSurfaceScreenGeometry,
    ) -> WebHelperProcessInfo:
        assert session_id == self.session.session_id
        self.synced_geometries.append(geometry)
        return _helper_running_info()


def _make_fill_record(
    tmp_path: Path,
    *,
    area_key: WebHostAreaKey = _DEFAULT_AREA_KEY,
    container: WebHostPlacementRect = _DEFAULT_CONTAINER,
    display_scale: float = 1.0,
    avoid_side_panels: bool = False,
    minimum: tuple[int, int] | None = None,
    transparent: bool | None = None,
) -> tuple[WebWindowRegistry, WebWindowRecord, WebSessionInfo]:
    page = tmp_path / "index.html"
    page.write_text("<!doctype html><html><body></body></html>", encoding="utf-8")
    policy = web.window_fill(minimum=minimum, avoid_side_panels=avoid_side_panels)
    spec = web.window(web.local_app("index.html"), size=policy, transparent=transparent)
    plan = plan_web_window_session(
        plugin_id="plugin.fill",
        client_key="plugin.fill",
        window_key="canvas",
        spec=spec,
        default_root=tmp_path,
        area_key=area_key,
        display_scale=display_scale,
    )
    plan = replace(plan, resize_policy=policy)
    fitted = fit_web_window_plan(plan, container)
    session = replace(_session_from_request(fitted.session_request), status=WebSessionStatus.RUNNING)
    registry = WebWindowRegistry()
    registry.register(fitted.record)
    bound = registry.bind_session(
        plugin_id="plugin.fill",
        window_key="canvas",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    registry.set_resize_policy(bound, policy)
    return registry, bound, session


def test_fill_window_geometry_handles_fractional_dpi_bounds_and_collapse() -> None:
    policy = web.window_fill(minimum=(320, 240), maximum=(2000, 1500))
    # Fractional DPI 1.2: 1919px / 1.2 = 1599 CSS px -> round(1599 * 1.2) = 1919px exact.
    result = fill_window_geometry(policy, scale_factor=1.2, container=WebTitlebarContainerRect(0, 0, 1919, 1079))
    assert result is not None
    rect, viewport = result
    assert viewport == WebViewportSize(1599, 899)
    assert rect == WebWindowRect(0, 0, 1919, 1079)

    # Fractional DPI 1.5 with odd width 1919: never overflows container, top stays flush.
    odd = fill_window_geometry(policy, scale_factor=1.5, container=WebTitlebarContainerRect(0, 0, 1919, 1079))
    assert odd is not None
    odd_rect, odd_viewport = odd
    assert odd_rect.width <= 1919 and odd_rect.height <= 1079
    assert odd_rect.y + odd_rect.height == 1079
    assert odd_viewport == WebViewportSize(1279, 719)

    # Collapsed/minimized area returns None to avoid CEF 0x0/1x1 resize stalls.
    assert fill_window_geometry(policy, scale_factor=1.0, container=WebTitlebarContainerRect(0, 0, 1, 800)) is None
    assert fill_window_geometry(policy, scale_factor=1.0, container=WebTitlebarContainerRect(0, 0, 800, 0)) is None

    # Tight area clamps to minimum while keeping top aligned with the region top.
    tight = fill_window_geometry(policy, scale_factor=1.0, container=WebTitlebarContainerRect(0, 0, 200, 150))
    assert tight is not None
    tight_rect, tight_viewport = tight
    assert tight_viewport == WebViewportSize(320, 240)
    assert tight_rect.y + tight_rect.height == 150


def test_fill_plan_opens_flush_and_rejects_missing_container(tmp_path: Path) -> None:
    page = tmp_path / "index.html"
    page.write_text("<!doctype html><html><body></body></html>", encoding="utf-8")
    policy = web.window_fill()
    plan = plan_web_window_session(
        plugin_id="plugin.fill",
        client_key="plugin.fill",
        window_key="canvas",
        spec=web.window(web.local_app("index.html"), size=policy),
        default_root=tmp_path,
        area_key=WebHostAreaKey(10, 100),
        display_scale=1.0,
    )
    plan = replace(plan, resize_policy=policy)

    fitted = fit_web_window_plan(plan, WebHostPlacementRect(0.0, 0.0, 1440.0, 900.0))
    assert fitted.record.rect == WebWindowRect(0, 0, 1440, 900)
    assert fitted.record.viewport == WebViewportSize(1440, 900)

    with pytest.raises(WebSessionError) as exc_info:
        fit_web_window_plan(plan, None)
    assert exc_info.value.code is WebSessionErrorCode.INVALID_WEB_WINDOW_PLAN


def test_fill_draw_observer_and_flush_resize_in_place_and_coalesce_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, record, session = _make_fill_record(tmp_path)
    state = WebHostFillLayoutState()
    port = _FakeFillGeometryPort(session, defer_ack=True)
    current_container = WebTitlebarContainerRect(0, 0, 1920, 1080)
    scheduled_timers: list[object] = []

    def _register_timer(cb: Callable[[], float | None], **_kwargs: object) -> None:
        scheduled_timers.append(cb)

    def _is_timer_registered(_cb: object) -> bool:
        return True

    monkeypatch.setattr("nexus_web.backend.register_timer", _register_timer)
    monkeypatch.setattr("nexus_web.backend.is_timer_registered", _is_timer_registered)
    monkeypatch.setattr("nexus_web.host.window.fill_layout.sync_helper_surface_geometry", _noop_args)
    monkeypatch.setattr("nexus_web.host.window.fill_layout.tag_window_area_redraw", _noop_record)

    assert observe_fill_windows_in_draw(
        area_key=WebHostAreaKey(10, 100),
        records=(record,),
        registry=registry,
        state=state,
        container_for_area=lambda _k: current_container,
        scale_for_window=lambda _w: 1.0,
    )
    assert len(scheduled_timers) == 1

    # Flush sends async resize on Windows; record commits on ACK without rescheduling duplicates.
    updates = flush_dirty_fill_windows(
        registry=registry,
        state=state,
        geometry_port=port,
        container_for_area=lambda _k: current_container,
        scale_for_window=lambda _w: 1.0,
        interactive_coalesce=True,
    )
    assert updates == 1
    assert len(port.updates) == 1
    assert not observe_fill_windows_in_draw(
        area_key=WebHostAreaKey(10, 100),
        records=(record,),
        registry=registry,
        state=state,
        container_for_area=lambda _k: current_container,
        scale_for_window=lambda _w: 1.0,
    )

    port.acknowledge_last()
    updated = registry.get(plugin_id="plugin.fill", window_key="canvas")
    assert updated is not None
    assert updated.rect == WebWindowRect(0, 0, 1920, 1080)
    assert updated.viewport == WebViewportSize(1920, 1080)

    # Returning to the previous size while a larger resize is still in flight must still supersede it.
    current_container = WebTitlebarContainerRect(0, 0, 2200, 1200)
    assert observe_fill_windows_in_draw(
        area_key=WebHostAreaKey(10, 100),
        records=(updated,),
        registry=registry,
        state=state,
        container_for_area=lambda _k: current_container,
        scale_for_window=lambda _w: 1.0,
    )
    assert (
        flush_dirty_fill_windows(
            registry=registry,
            state=state,
            geometry_port=port,
            container_for_area=lambda _k: current_container,
            scale_for_window=lambda _w: 1.0,
            interactive_coalesce=True,
        )
        == 1
    )
    current_container = WebTitlebarContainerRect(0, 0, 1920, 1080)
    assert observe_fill_windows_in_draw(
        area_key=WebHostAreaKey(10, 100),
        records=(updated,),
        registry=registry,
        state=state,
        container_for_area=lambda _k: current_container,
        scale_for_window=lambda _w: 1.0,
    )
    assert (
        flush_dirty_fill_windows(
            registry=registry,
            state=state,
            geometry_port=port,
            container_for_area=lambda _k: current_container,
            scale_for_window=lambda _w: 1.0,
            interactive_coalesce=True,
        )
        == 1
    )
    assert port.updates[-1][0] == WebWindowRect(0, 0, 1920, 1080)


def test_fill_window_opts_out_of_titlebar_recovery_and_css_drag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, _record, session = _make_fill_record(tmp_path, transparent=True)
    session = replace(
        session,
        interaction=replace(
            session.interaction,
            transparent=True,
            hit_test=WebHitTestMode.VISIBLE,
            drag_region=WebDragRegionMode.CSS,
        ),
        hit_snapshot=WebHitSnapshot(
            version=1,
            surface_size=WebViewportSize(1200, 800),
            shapes=(WebHitShape(WebHitShapeKind.RECT, 0.0, 0.0, 1200.0, 800.0),),
        ),
        drag_snapshot=WebDragSnapshot(
            version=1,
            surface_size=WebViewportSize(1200, 800),
            drag_rects=(WebDragRect(0.0, 0.0, 1200.0, 64.0),),
            no_drag_rects=(),
        ),
    )

    # Titlebar recovery must leave fill windows flush at y=0 instead of shifting down 64px.
    recovery_state = WebHostTitlebarRecoveryState()
    port = _FakeFillGeometryPort(session)
    assert (
        sync_titlebar_recovery_windows(
            registry=registry,
            container_for_area=lambda _k: WebTitlebarContainerRect(0, 0, 1200, 800),
            geometry_port=port,
            pending=recovery_state.pending,
            observed_environments=recovery_state.observed_environments,
            now_monotonic=10.0,
        )
        == 0
    )
    assert not port.updates

    # CSS data-nexus-drag markers inside a fill window must route to WEB, never WINDOW_DRAG.
    def _active_session(_rt: object, _sid: str) -> WebSessionInfo:
        return session

    monkeypatch.setattr("nexus_web.host.input.pointer.hit.active_session_by_id", _active_session)
    hit = hit_test_web_host_pointer(
        area_key=WebHostAreaKey(10, 100),
        x=100.0,
        y=780.0,
        registry=registry,
    )
    assert hit is not None
    assert hit.decision.owner is WebPointerOwner.WEB


def test_fullscreen_retarget_schedules_fill_layout_sync(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    registry, _record, _session = _make_fill_record(tmp_path, area_key=WebHostAreaKey(10, 100))
    lifecycle_state = WebHostAreaLifecycleState()
    scheduled: list[WebWindowRecord] = []

    monkeypatch.setattr("nexus_web.host.window.area_lifecycle.sync_helper_surface_geometry", _noop_args)
    monkeypatch.setattr("nexus_web.host.window.fill_layout.schedule_fill_layout_sync", scheduled.append)

    reconcile_web_host_area_layout(
        registry=registry,
        snapshots=(
            WebHostWindowLifecycleSnapshot(
                window_pointer=10,
                fullscreen=False,
                areas=(WebHostAreaLifecycleSnapshot(WebHostAreaKey(10, 100), (5001,)),),
            ),
        ),
        state=lifecycle_state,
    )
    reconcile_web_host_area_layout(
        registry=registry,
        snapshots=(
            WebHostWindowLifecycleSnapshot(
                window_pointer=10,
                fullscreen=True,
                areas=(WebHostAreaLifecycleSnapshot(WebHostAreaKey(10, 200), (5001,)),),
            ),
        ),
        state=lifecycle_state,
    )

    assert len(scheduled) == 1
    assert scheduled[0].area_key == WebHostAreaKey(10, 200)
