from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from nexus_web import web
from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.host import WebHostAreaKey, WebWindowRecord, WebWindowRegistry, plan_web_window_session
from nexus_web.host.window.area_lifecycle import (
    WebHostAreaLifecycleSnapshot,
    WebHostAreaLifecycleState,
    WebHostWindowLifecycleSnapshot,
    reconcile_web_host_area_layout,
)
from nexus_web.host.window.layout_update import WebHostLayoutUpdateEnvironment, update_web_window_layout
from nexus_web.host.window.titlebar_recovery import WebTitlebarContainerRect
from qa.tests.runtime.host._host_fakes import _session_from_request

_DEFAULT_AREA_KEY = WebHostAreaKey(10, 100)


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


class _FakeLayoutPort:
    def __init__(self, session: WebSessionInfo) -> None:
        self.session = session
        self.updates: list[tuple[WebWindowRect, WebViewportSize, WebBackingPixelSize, float]] = []

    def update_visible_session_geometry(
        self,
        session_id: str,
        *,
        rect: WebWindowRect,
        css_viewport_size: WebViewportSize,
        pixel_size: WebBackingPixelSize,
        scale_factor: float,
    ) -> WebSessionInfo:
        assert session_id == self.session.session_id
        self.updates.append((rect, css_viewport_size, pixel_size, scale_factor))
        self.session = replace(
            self.session,
            rect=rect,
            css_viewport_size=css_viewport_size,
            pixel_size=pixel_size,
            scale_factor=scale_factor,
            status=WebSessionStatus.RUNNING,
        )
        return self.session

    def sync_visible_session_surface_geometry(
        self,
        session_id: str,
        geometry: WebSurfaceScreenGeometry,
    ) -> WebHelperProcessInfo:
        assert session_id == self.session.session_id
        return _helper_running_info()


def _make_floating_record(
    tmp_path: Path,
    *,
    auto_fit: bool = False,
    resizable: bool = False,
    minimum: tuple[int, int] | None = (200, 150),
    maximum: tuple[int, int] | None = (1200, 900),
    area_key: WebHostAreaKey = _DEFAULT_AREA_KEY,
) -> tuple[WebWindowRegistry, WebWindowRecord, WebSessionInfo]:
    page = tmp_path / "index.html"
    page.write_text("<!doctype html><html><body></body></html>", encoding="utf-8")
    size = web.window_size((600, 400), minimum=minimum, maximum=maximum, resizable=resizable, auto_fit=auto_fit)
    spec = web.window(web.local_app("index.html"), size=size, placement=web.window_placement("center"))
    plan = plan_web_window_session(
        plugin_id="plugin.layout",
        client_key="plugin.layout",
        window_key="main",
        spec=spec,
        default_root=tmp_path,
        area_key=area_key,
    )
    record = replace(plan.record, rect=WebWindowRect(100, 100, 600, 400), scale_factor=1.0, auto_display_scale=True)
    request = replace(plan.session_request, rect=record.rect, scale_factor=1.0)
    session = replace(_session_from_request(request), status=WebSessionStatus.RUNNING)
    registry = WebWindowRegistry()
    registry.register(record)
    bound = registry.bind_session(
        plugin_id="plugin.layout",
        window_key="main",
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    if resizable or auto_fit:
        registry.set_resize_policy(bound, size)
    return registry, bound, session


def test_layout_update_supports_placement_size_and_floating_fill_transitions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, _record, session = _make_floating_record(tmp_path, auto_fit=True, resizable=True)
    port = _FakeLayoutPort(session)
    container = WebTitlebarContainerRect(0, 0, 1600, 1000)
    monkeypatch.setattr("nexus_web.host.window.layout_update.sync_helper_surface_geometry", _noop_args)
    monkeypatch.setattr("nexus_web.host.window.layout_update.tag_window_area_redraw", _noop_record)
    env = WebHostLayoutUpdateEnvironment(
        registry=registry,
        geometry_port=port,
        container_for_area=lambda _k: container,
        scale_for_window=lambda _w: 1.0,
        reconcile_area=False,
    )

    # 1. Placement-only move keeps dimensions and preserves auto_display_scale.
    moved = update_web_window_layout(
        plugin_id="plugin.layout",
        client_key="plugin.layout",
        window_key="main",
        placement=web.window_placement("top_right", margin=(20, 20)),
        environment=env,
    )
    assert moved.css_viewport_size == WebViewportSize(600, 400)
    rec = registry.get(plugin_id="plugin.layout", window_key="main")
    assert rec is not None and rec.auto_display_scale is True
    assert rec.rect.x == 1600 - 600 - 20

    # 2. Tuple size updates viewport and auto_fit preferred_viewport in place.
    resized = update_web_window_layout(
        plugin_id="plugin.layout",
        client_key="plugin.layout",
        window_key="main",
        size=(800, 500),
        environment=env,
    )
    assert resized.css_viewport_size == WebViewportSize(800, 500)
    rec = registry.get(plugin_id="plugin.layout", window_key="main")
    assert rec is not None and registry.preferred_viewport(rec) == WebViewportSize(800, 500)

    # 3. Bounds check rejects tuple outside declared min/max.
    with pytest.raises(WebSessionError) as bound_exc:
        update_web_window_layout(
            plugin_id="plugin.layout",
            client_key="plugin.layout",
            window_key="main",
            size=(100, 100),
            environment=env,
        )
    assert bound_exc.value.code is WebSessionErrorCode.INVALID_SIZE

    # 4. Transition live window Floating -> Fill without recreating session.
    filled = update_web_window_layout(
        plugin_id="plugin.layout",
        client_key="plugin.layout",
        window_key="main",
        size=web.window_fill(avoid_side_panels=False),
        environment=env,
    )
    assert filled.session_id == session.session_id
    assert filled.rect == WebWindowRect(0, 0, 1600, 1000)
    rec = registry.get(plugin_id="plugin.layout", window_key="main")
    assert rec is not None and rec.placement is None
    policy = registry.resize_policy(rec)
    assert policy is not None and policy.fill_area is True
    assert registry.resize_policies[(rec.plugin_id, rec.window_key)].layout_pending is True

    # 5. Tuple size or placement alone is rejected while in fill mode.
    with pytest.raises(WebSessionError) as fill_exc:
        update_web_window_layout(
            plugin_id="plugin.layout",
            client_key="plugin.layout",
            window_key="main",
            placement=web.window_placement("center"),
            environment=env,
        )
    assert fill_exc.value.code is WebSessionErrorCode.INVALID_SIZE

    # 6. Transition live window Fill -> Floating on the same session.
    back = update_web_window_layout(
        plugin_id="plugin.layout",
        client_key="plugin.layout",
        window_key="main",
        size=web.window_size((700, 450)),
        placement=web.window_placement("center"),
        environment=env,
    )
    assert back.session_id == session.session_id
    assert back.css_viewport_size == WebViewportSize(700, 450)
    assert back.rect == WebWindowRect(450, 275, 700, 450)


def test_layout_update_reconciles_fullscreen_area_before_computing_fill(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    registry, _record, session = _make_floating_record(tmp_path, area_key=WebHostAreaKey(10, 100))
    port = _FakeLayoutPort(session)
    lifecycle_state = WebHostAreaLifecycleState()
    monkeypatch.setattr("nexus_web.host.window.area_lifecycle.sync_helper_surface_geometry", _noop_args)
    monkeypatch.setattr("nexus_web.host.window.layout_update.sync_helper_surface_geometry", _noop_args)
    monkeypatch.setattr("nexus_web.host.window.layout_update.tag_window_area_redraw", _noop_record)
    monkeypatch.setattr(
        "nexus_web.host.window.area_lifecycle.get_web_host_area_lifecycle_state",
        lambda: lifecycle_state,
    )

    # Seed normal lineage on area 100.
    reconcile_web_host_area_layout(
        registry=registry,
        snapshots=(
            WebHostWindowLifecycleSnapshot(
                window_pointer=10,
                fullscreen=False,
                areas=(WebHostAreaLifecycleSnapshot(WebHostAreaKey(10, 100), (777,)),),
            ),
        ),
        state=lifecycle_state,
    )

    class _FullscreenBackend:
        def list_window_area_lifecycle_snapshots(self) -> tuple[WebHostWindowLifecycleSnapshot, ...]:
            return (
                WebHostWindowLifecycleSnapshot(
                    window_pointer=10,
                    fullscreen=True,
                    areas=(WebHostAreaLifecycleSnapshot(WebHostAreaKey(10, 200), (777,)),),
                ),
            )

    containers = {
        WebHostAreaKey(10, 100): WebTitlebarContainerRect(0, 0, 1000, 600),
        WebHostAreaKey(10, 200): WebTitlebarContainerRect(0, 0, 2560, 1440),
    }
    updated = update_web_window_layout(
        plugin_id="plugin.layout",
        client_key="plugin.layout",
        window_key="main",
        size=web.window_fill(),
        environment=WebHostLayoutUpdateEnvironment(
            registry=registry,
            geometry_port=port,
            backend=_FullscreenBackend(),  # type: ignore[arg-type]
            container_for_area=containers.get,
            scale_for_window=lambda _w: 1.0,
            reconcile_area=True,
        ),
    )

    assert updated.rect == WebWindowRect(0, 0, 2560, 1440)
    rec = registry.get(plugin_id="plugin.layout", window_key="main")
    assert rec is not None and rec.area_key == WebHostAreaKey(10, 200)
