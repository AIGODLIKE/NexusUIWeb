"""Single-source window display scale: truth source, derivation, invariants.

Locks the fix for the Retina 4x offscreen texture bug: window geometry must be
derived from exactly one display scale, the draw rect must equal the backing
pixel size, and OS display scaling must never be counted twice.
"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.backend import current_web_window_display_scale
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.interaction import WebDocumentMetrics, WebDragSnapshot, WebHitSnapshot, WebTextFocusSnapshot
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus, WebSlotInfo, WebSlotStatus
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import (
    WebBackingPixelSize,
    WebViewportSize,
    WebWindowRect,
    WebWindowSpec,
)
from nexus_web.host import WebHostAreaKey, WebWindowSessionPlan, plan_web_window_session
from nexus_web.host.window.display_refresh import (
    _PendingDisplayRefresh,
    sync_display_refresh_windows,
)
from nexus_web.host.window.display_scale import (
    DISPLAY_SCALE_SETTLE_SECONDS,
    _PendingDisplayScale,
    sync_auto_display_scale_windows,
)
from nexus_web.host.window.registry import WebWindowRegistry
from nexus_web.runtime.geometry import WebSessionGeometry, validate_web_session_geometry
from nexus_web.runtime.session.state.request_validation import validate_session_request
from nexus_web.runtime.session.state.store import WebSessionStore


def test_auto_fit_retains_preferences_across_space_changes_and_successful_manual_axes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web.host.input.pointer.resize import apply_resize_geometry
    from nexus_web.host.window import titlebar_recovery
    from nexus_web.host.window.titlebar_recovery import WebTitlebarContainerRect

    registry = _watched_registry(tmp_path)
    record = registry.list_records()[0]
    policy = web.window_size((300, 200), minimum=(100, 80), resizable=True, auto_fit=True)
    registry.set_resize_policy(record, policy)
    container: WebTitlebarContainerRect | None = WebTitlebarContainerRect(0, 0, 200, 180)

    def container_for_record(_record: object, *, resize_policy: object = None) -> WebTitlebarContainerRect | None:
        return container

    monkeypatch.setattr(titlebar_recovery, "record_recovery_container", container_for_record)
    port = _RecordingGeometryPort()
    pending: dict[str, _PendingDisplayScale] = {}

    def settle() -> None:
        _sync(registry, port=port, pending=pending, target=1.0005, now=0)
        _sync(registry, port=port, pending=pending, target=1.0005, now=1)

    settle()
    shrunk = registry.list_records()[0]
    assert shrunk.viewport == WebViewportSize(176, 92)
    assert registry.preferred_viewport(shrunk) == WebViewportSize(300, 200)
    container = WebTitlebarContainerRect(0, 0, 600, 400)
    settle()
    assert registry.list_records()[0].viewport == WebViewportSize(300, 200)
    container = WebTitlebarContainerRect(0, 0, 200, 180)
    settle()
    shrunk = registry.list_records()[0]
    resized = port.update_visible_session_geometry(
        shrunk.session_id or "",
        rect=replace(shrunk.rect, width=150),
        css_viewport_size=WebViewportSize(150, shrunk.viewport.height),
        pixel_size=replace(shrunk.pixel_size, width=150),
        scale_factor=1.0,
    )
    apply_resize_geometry(registry, shrunk, resized, direction=(1, 0))
    assert registry.preferred_viewport(shrunk) == WebViewportSize(150, 200)
    container = WebTitlebarContainerRect(0, 0, 600, 400)
    settle()
    assert registry.list_records()[0].viewport == WebViewportSize(150, 200)
    # A later automatic fit and an unavailable Area never become manual intent.
    container = WebTitlebarContainerRect(0, 0, 40, 40)
    settle()
    assert registry.list_records()[0].viewport == WebViewportSize(100, 80)
    assert registry.preferred_viewport(shrunk) == WebViewportSize(150, 200)
    for container in (None, WebTitlebarContainerRect(0, 0, math.nan, 180)):
        settle()
        assert registry.list_records()[0].viewport == WebViewportSize(100, 80)
        assert registry.preferred_viewport(shrunk) == WebViewportSize(150, 200)
    registry.set_hidden(registry.list_records()[0], True)
    container = WebTitlebarContainerRect(0, 0, 600, 400)
    settle()
    assert registry.list_records()[0].viewport == WebViewportSize(100, 80)
    registry.set_hidden(registry.list_records()[0], False)
    settle()
    assert registry.list_records()[0].viewport == WebViewportSize(150, 200)
    registry.close(plugin_id=record.plugin_id, window_key=record.window_key)
    registry.register(record)
    reopened = registry.bind_session(
        plugin_id=record.plugin_id, window_key=record.window_key, session_id="new", surface_id="new"
    )
    registry.set_resize_policy(reopened, policy)
    registry.accept_manual_size(reopened, resized, (1, 0))
    assert registry.preferred_viewport(reopened) == WebViewportSize(300, 200)
    other = replace(reopened, window_key="other", session_id="other")
    registry.register(other)
    registry.set_resize_policy(other, policy)
    registry.accept_manual_size(reopened, replace(resized, session_id="new"), (1, 0))
    assert registry.preferred_viewport(other) == WebViewportSize(300, 200)


def test_auto_fit_open_uses_bounds_and_requires_a_valid_region(tmp_path: Path) -> None:
    from nexus_web.host.window.placement import WebHostPlacementRect
    from nexus_web.host.window.session_plan import fit_web_window_plan

    policy = web.window_size((300, 200), minimum=(100, 80), auto_fit=True)
    plan = replace(_plan(tmp_path, display_scale=2.0), resize_policy=policy)
    for container in (
        None,
        WebHostPlacementRect(0, 0, 0, 180),
        WebHostPlacementRect(0, 0, math.nan, 180),
        WebHostPlacementRect(0, 0, 200, math.inf),
        WebHostPlacementRect(math.inf, 0, 200, 180),
    ):
        with pytest.raises(WebSessionError, match="target editor region"):
            fit_web_window_plan(plan, container)
    fitted = fit_web_window_plan(
        replace(_plan(tmp_path, display_scale=2.0), resize_policy=policy), WebHostPlacementRect(0, 0, 400, 360)
    ).record
    assert fitted.viewport == WebViewportSize(176, 124)
    assert fitted.pixel_size.width == fitted.rect.width == 352


def _plan(
    tmp_path: Path, *, position: tuple[int, int] = (0, 0), display_scale: float | None = None
) -> WebWindowSessionPlan:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    return plan_web_window_session(
        plugin_id="plugin.scale",
        client_key="client.scale",
        window_key="scale-window",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((300, 200))),
        default_root=tmp_path,
        position=position,
        display_scale=display_scale,
    )


def test_backend_display_scale_defaults_to_one_without_blender() -> None:
    assert current_web_window_display_scale() == 1.0


def test_plan_derives_rect_and_pixel_size_from_one_display_scale(tmp_path: Path) -> None:
    plan = _plan(tmp_path, display_scale=2.0)
    request = plan.session_request
    assert request.scale_factor == 2.0
    assert request.css_viewport_size == WebViewportSize(width=300, height=200)
    assert request.pixel_size == WebBackingPixelSize(width=600, height=400)
    assert request.rect == WebWindowRect(x=0, y=0, width=600, height=400)
    assert plan.record.rect == request.rect
    assert plan.record.pixel_size == request.pixel_size
    assert plan.record.scale_factor == request.scale_factor


def test_plan_fractional_scale_rounds_rect_and_pixels_identically(tmp_path: Path) -> None:
    plan = _plan(tmp_path, display_scale=1.5)
    request = plan.session_request
    assert request.pixel_size == WebBackingPixelSize(width=450, height=300)
    assert (request.rect.width, request.rect.height) == (450, 300)


def test_plan_position_moves_rect_origin_only(tmp_path: Path) -> None:
    plan = _plan(tmp_path, position=(40, 30), display_scale=2.0)
    rect = plan.session_request.rect
    assert (rect.x, rect.y) == (40, 30)
    assert (rect.width, rect.height) == (600, 400)


def test_plan_defaults_to_backend_truth_source(tmp_path: Path) -> None:
    # Headless (no bpy): the backend truth source reports 1.0, so geometry
    # stays CSS-sized. Inside Blender the same path picks up system.ui_scale.
    plan = _plan(tmp_path)
    request = plan.session_request
    assert request.scale_factor == 1.0
    assert request.rect == WebWindowRect(x=0, y=0, width=300, height=200)
    assert request.pixel_size == WebBackingPixelSize(width=300, height=200)


@pytest.mark.parametrize("bad_scale", [0.0, -1.0, math.inf, math.nan])
def test_plan_rejects_non_positive_or_non_finite_display_scale(tmp_path: Path, bad_scale: float) -> None:
    with pytest.raises(WebSessionError) as excinfo:
        _plan(tmp_path, display_scale=bad_scale)
    assert excinfo.value.code == WebSessionErrorCode.INVALID_WEB_WINDOW_PLAN


def test_geometry_validator_accepts_one_to_one_rect_and_pixels() -> None:
    validate_web_session_geometry(
        WebSessionGeometry(
            rect=WebWindowRect(x=5, y=7, width=200, height=160),
            css_viewport_size=WebViewportSize(width=100, height=80),
            pixel_size=WebBackingPixelSize(width=200, height=160),
            scale_factor=2.0,
        )
    )


def test_geometry_validator_rejects_rect_pixel_size_mismatch() -> None:
    # The historical bug shape: pixel size consistent with the scale factor,
    # but the draw rect covering a different pixel count (oversampling).
    with pytest.raises(WebSessionError) as excinfo:
        validate_web_session_geometry(
            WebSessionGeometry(
                rect=WebWindowRect(x=0, y=0, width=100, height=80),
                css_viewport_size=WebViewportSize(width=100, height=80),
                pixel_size=WebBackingPixelSize(width=200, height=160),
                scale_factor=2.0,
            )
        )
    assert excinfo.value.code == WebSessionErrorCode.INVALID_SESSION_REQUEST


@pytest.mark.parametrize("bad_refresh_hz", [0.0, 1.0, -1.0, 1000.1, math.inf, math.nan])
def test_session_request_rejects_invalid_display_refresh(
    tmp_path: Path,
    bad_refresh_hz: float,
) -> None:
    request = replace(_plan(tmp_path).session_request, display_refresh_hz=bad_refresh_hz)

    with pytest.raises(WebSessionError) as excinfo:
        validate_session_request(request)

    assert excinfo.value.code == WebSessionErrorCode.INVALID_SESSION_REQUEST


class _FakeSystem:
    # ui_scale is Blender's complete multiplier; pixel_size deliberately set
    # to a value that would double the result if it were (wrongly) applied.
    ui_scale = 2.0
    pixel_size = 2.0


class _FakePreferences:
    system = _FakeSystem()


class _FakeContext:
    preferences = _FakePreferences()
    window_manager = None


class _FakeBpy:
    context = _FakeContext()


def test_backend_display_scale_never_multiplies_pixel_size(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression for the 4x texture bug: ui_scale=2.0 with pixel_size=2.0 must
    # yield 2.0 (not 4.0) - OS display scaling is already inside ui_scale.
    from nexus_web.backend.viewport.display import metrics as backend_display

    monkeypatch.setattr(backend_display.environment, "load_bpy_module", lambda: _FakeBpy())

    assert current_web_window_display_scale() == 2.0


def test_plan_marks_auto_display_scale(tmp_path: Path) -> None:
    assert _plan(tmp_path).record.auto_display_scale is True
    assert _plan(tmp_path, display_scale=2.0).record.auto_display_scale is False


def test_backend_per_window_scale_falls_back_headless() -> None:
    # Without bpy the window lookup fails, so the per-window path degrades to
    # the process-global truth (1.0 headless).
    assert current_web_window_display_scale(window_pointer=12345) == 1.0


def test_per_window_scale_combines_preference_and_os_scale(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.backend.viewport.display import metrics as backend_display

    class _ViewPrefs:
        # The user-facing "Resolution Scale" preference (view.ui_scale).
        ui_scale = 1.5

    class _SystemPrefs:
        # Sentinel: the per-window path must combine the preference with the
        # window's OS scale, not read the process-global effective value.
        ui_scale = 99.0

    class _Prefs:
        view = _ViewPrefs()
        system = _SystemPrefs()

    class _Ctx:
        preferences = _Prefs()

    class _Bpy:
        context = _Ctx()

    def _fake_bpy() -> object:
        return _Bpy()

    def _fake_window(window_pointer: int) -> object:
        return object()

    def _fake_os_scale(window: object | None) -> float:
        return 2.0

    monkeypatch.setattr(backend_display.environment, "load_bpy_module", _fake_bpy)
    monkeypatch.setattr(backend_display.area_backend, "find_window_by_pointer", _fake_window)
    monkeypatch.setattr(backend_display, "_resolve_display_scale", _fake_os_scale)
    assert current_web_window_display_scale(window_pointer=987654321) == 3.0


def test_plan_resolves_scale_for_target_window(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import nexus_web.backend as backend_package

    captured: list[int | None] = []

    def _fake_scale(*, window_pointer: int | None = None) -> float:
        captured.append(window_pointer)
        return 2.0

    monkeypatch.setattr(backend_package, "current_web_window_display_scale", _fake_scale)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.scale",
        client_key="client.scale",
        window_key="scale-window-pointer",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((300, 200))),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=777, area_pointer=888),
    )
    assert captured == [777]
    assert plan.record.scale_factor == 2.0


def test_geometry_update_preserves_page_state_on_scale_only_rebuild() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.scale",
            client_key="client.scale",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
            rect=WebWindowRect(x=0, y=0, width=100, height=80),
            css_viewport_size=WebViewportSize(width=100, height=80),
            pixel_size=WebBackingPixelSize(width=100, height=80),
            scale_factor=1.0,
        )
    )
    viewport = WebViewportSize(width=100, height=80)
    drag = WebDragSnapshot(version=1, surface_size=viewport, drag_rects=(), no_drag_rects=())
    hit = WebHitSnapshot(version=1, surface_size=viewport, shapes=())
    metrics = WebDocumentMetrics(css_width=100, css_height=80, device_scale_factor=1.0, viewport_version=1)
    focus = WebTextFocusSnapshot(version=1, focused=True, editable=True, element_tag="INPUT")
    store.update_interaction_snapshot(
        session.session_id, document_metrics=metrics, hit_snapshot=hit, drag_snapshot=drag
    )
    store.update_text_focus(session.session_id, text_focus=focus)

    # Scale-only rebuild: CSS viewport unchanged, so page-reported CSS-space
    # state stays valid and must survive (window dragging depends on it).
    rescaled = store.update_geometry(
        session.session_id,
        WebSessionGeometry(
            rect=WebWindowRect(x=0, y=0, width=200, height=160),
            css_viewport_size=viewport,
            pixel_size=WebBackingPixelSize(width=200, height=160),
            scale_factor=2.0,
        ),
        requires_new_frame=True,
        message="scale rebuild",
    )
    assert rescaled.drag_snapshot == drag
    assert rescaled.hit_snapshot == hit
    assert rescaled.document_metrics == metrics
    assert rescaled.text_focus == focus

    # A CSS viewport change invalidates the layout the snapshots describe.
    resized = store.update_geometry(
        session.session_id,
        WebSessionGeometry(
            rect=WebWindowRect(x=0, y=0, width=240, height=160),
            css_viewport_size=WebViewportSize(width=120, height=80),
            pixel_size=WebBackingPixelSize(width=240, height=160),
            scale_factor=2.0,
        ),
        requires_new_frame=True,
        message="css resize",
    )
    assert resized.drag_snapshot is None
    assert resized.hit_snapshot is None
    assert resized.document_metrics is None
    assert resized.text_focus == focus


class _RecordingGeometryPort:
    def __init__(
        self,
        *,
        error: WebSessionError | None = None,
        result_status: WebSessionStatus = WebSessionStatus.RUNNING,
    ) -> None:
        self.error = error
        self.result_status = result_status
        self.calls: list[tuple[str, WebWindowRect, WebViewportSize, WebBackingPixelSize, float]] = []

    def update_visible_session_geometry(
        self,
        session_id: str,
        *,
        rect: WebWindowRect,
        css_viewport_size: WebViewportSize,
        pixel_size: WebBackingPixelSize,
        scale_factor: float,
    ) -> WebSessionInfo:
        if self.error is not None:
            raise self.error
        self.calls.append((session_id, rect, css_viewport_size, pixel_size, scale_factor))
        return _session_result(
            session_id=session_id,
            rect=rect,
            css_viewport_size=css_viewport_size,
            pixel_size=pixel_size,
            scale_factor=scale_factor,
            status=self.result_status,
        )


def _session_result(
    *,
    session_id: str,
    rect: WebWindowRect,
    css_viewport_size: WebViewportSize,
    pixel_size: WebBackingPixelSize,
    scale_factor: float,
    status: WebSessionStatus,
) -> WebSessionInfo:
    is_error = status is WebSessionStatus.ERROR
    return WebSessionInfo(
        session_id=session_id,
        plugin_id="plugin.scale",
        client_key="client.scale",
        helper_key="helper.scale",
        browser_state_key="runtime/default",
        surface_id="surface-scale",
        source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        status=status,
        slot=WebSlotInfo(
            slot_id=None if is_error else 0,
            status=WebSlotStatus.FAULTED if is_error else WebSlotStatus.RUNNING,
            message="failed" if is_error else "running",
        ),
        rect=rect,
        css_viewport_size=css_viewport_size,
        pixel_size=pixel_size,
        scale_factor=scale_factor,
        browser_id=None if is_error else 1,
        document_id=None if is_error else "document.scale",
        current_url=None if is_error else "file:///tmp/index.html",
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=False,
        hidden=False,
        debug_name=None,
        created_at_monotonic=0.0,
        updated_at_monotonic=0.0,
        error_code=WebSessionErrorCode.GEOMETRY_UPDATE_FAILED if is_error else None,
        message="failed" if is_error else "running",
        window_key="scale-window",
    )


def _watched_registry(tmp_path: Path, *, display_scale: float | None = None) -> WebWindowRegistry:
    registry = WebWindowRegistry()
    plan = _plan(tmp_path, display_scale=display_scale)
    registry.register(plan.record)
    registry.bind_session(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        session_id="session-scale",
        surface_id="surface-scale",
    )
    registry.update_frame_rate(
        plugin_id=plan.record.plugin_id,
        window_key=plan.record.window_key,
        display_refresh_hz=60.0,
        cef_target_fps=60,
    )
    return registry


def _sync(
    registry: WebWindowRegistry,
    *,
    port: _RecordingGeometryPort,
    pending: dict[str, _PendingDisplayScale],
    target: float | None,
    now: float,
) -> int:
    return sync_auto_display_scale_windows(
        registry=registry,
        scale_for_window=lambda _pointer: target,
        geometry_port=port,
        pending=pending,
        now_monotonic=now,
    )


def test_watcher_rescales_after_settle(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path)
    port = _RecordingGeometryPort()
    pending: dict[str, _PendingDisplayScale] = {}

    # First sighting arms the pending entry without touching the session.
    assert _sync(registry, port=port, pending=pending, target=2.0, now=0.0) == 0
    assert not port.calls
    # Same target after the settle window: one rescale, everything derived
    # from the new scale, registry record kept in sync.
    assert _sync(registry, port=port, pending=pending, target=2.0, now=DISPLAY_SCALE_SETTLE_SECONDS) == 1
    assert len(port.calls) == 1
    session_id, rect, css_viewport_size, pixel_size, scale_factor = port.calls[0]
    assert session_id == "session-scale"
    assert css_viewport_size == WebViewportSize(width=300, height=200)
    assert pixel_size == WebBackingPixelSize(width=600, height=400)
    assert (rect.width, rect.height) == (600, 400)
    assert scale_factor == 2.0
    record = registry.list_records()[0]
    assert record.scale_factor == 2.0
    assert record.pixel_size == pixel_size
    assert (record.rect.width, record.rect.height) == (600, 400)
    assert not pending


def test_watcher_ignores_explicit_scale_windows(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path, display_scale=1.5)
    port = _RecordingGeometryPort()
    pending: dict[str, _PendingDisplayScale] = {}
    assert _sync(registry, port=port, pending=pending, target=3.0, now=0.0) == 0
    assert _sync(registry, port=port, pending=pending, target=3.0, now=10.0) == 0
    assert not port.calls
    assert not pending


@pytest.mark.parametrize("status", [WebSessionStatus.RUNNING, WebSessionStatus.ERROR])
def test_explicit_maintenance_geometry_has_one_scale_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: WebSessionStatus
) -> None:
    from nexus_web import host
    from nexus_web.provider import local_endpoint
    from nexus_web.runtime.gateway import sessions

    registry = _watched_registry(tmp_path)
    port = _RecordingGeometryPort(result_status=status)
    monkeypatch.setattr(host, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(sessions, "update_visible_session_geometry", port.update_visible_session_geometry)
    # Blender's rounded UI scale can differ slightly from the display scale.
    target = 1.5972222089767456
    pixel = WebBackingPixelSize(width=round(300 * target), height=round(200 * target))
    local_endpoint._dispatch_runtime(
        "runtime_session_update_geometry",
        {
            "session_id": "session-scale",
            "rect": WebWindowRect(x=0, y=0, width=pixel.width, height=pixel.height),
            "css_viewport_size": WebViewportSize(width=300, height=200),
            "pixel_size": pixel,
            "scale_factor": target,
        },
    )
    record = registry.list_records()[0]
    assert record.auto_display_scale is (status is WebSessionStatus.ERROR)
    if status is WebSessionStatus.ERROR:
        return
    pending: dict[str, _PendingDisplayScale] = {}
    for now in (0.0, 1.0, 2.0):
        assert _sync(registry, port=port, pending=pending, target=1.6, now=now) == 0
    assert len(port.calls) == 1
    assert not pending
    assert registry.list_records()[0].scale_factor == target


def test_watcher_flapping_target_resets_settle(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path)
    port = _RecordingGeometryPort()
    pending: dict[str, _PendingDisplayScale] = {}
    assert _sync(registry, port=port, pending=pending, target=2.0, now=0.0) == 0
    # Target changed while settling: the pending entry is re-armed.
    assert _sync(registry, port=port, pending=pending, target=1.75, now=0.3) == 0
    assert _sync(registry, port=port, pending=pending, target=1.75, now=0.3 + DISPLAY_SCALE_SETTLE_SECONDS + 0.1) == 1
    assert port.calls[0][4] == 1.75


def test_watcher_skips_within_epsilon_and_invalid_targets(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path)
    record = registry.list_records()[0]
    registry.update_geometry(
        plugin_id=record.plugin_id,
        window_key=record.window_key,
        rect=replace(record.rect, width=3000),
        viewport=replace(record.viewport, width=3000),
        pixel_size=replace(record.pixel_size, width=3000),
        scale_factor=record.scale_factor,
    )
    port = _RecordingGeometryPort()
    pending: dict[str, _PendingDisplayScale] = {}
    assert _sync(registry, port=port, pending=pending, target=1.0005, now=0.0) == 0
    assert _sync(registry, port=port, pending=pending, target=1.0005, now=0.5) == 0
    assert not port.calls and not pending
    assert _sync(registry, port=port, pending=pending, target=None, now=1.0) == 0
    assert _sync(registry, port=port, pending=pending, target=math.nan, now=2.0) == 0
    assert not port.calls
    assert not pending


def test_watcher_swallows_update_errors_and_clears_pending(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path)
    port = _RecordingGeometryPort(error=WebSessionError(WebSessionErrorCode.TARGET_SESSION_NOT_FOUND, "session gone"))
    pending: dict[str, _PendingDisplayScale] = {}
    assert _sync(registry, port=port, pending=pending, target=2.0, now=0.0) == 0
    assert _sync(registry, port=port, pending=pending, target=2.0, now=DISPLAY_SCALE_SETTLE_SECONDS) == 0
    assert not pending
    # Record stays untouched when the runtime update failed.
    assert registry.list_records()[0].scale_factor == 1.0


def test_watcher_does_not_update_registry_when_runtime_returns_error_session(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path)
    port = _RecordingGeometryPort(result_status=WebSessionStatus.ERROR)
    pending: dict[str, _PendingDisplayScale] = {}

    assert _sync(registry, port=port, pending=pending, target=2.0, now=0.0) == 0
    assert _sync(registry, port=port, pending=pending, target=2.0, now=DISPLAY_SCALE_SETTLE_SECONDS) == 0
    assert len(port.calls) == 1
    assert not pending
    assert registry.list_records()[0].scale_factor == 1.0


def test_watcher_prunes_pending_for_closed_sessions(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path)
    port = _RecordingGeometryPort()
    pending: dict[str, _PendingDisplayScale] = {}
    assert _sync(registry, port=port, pending=pending, target=2.0, now=0.0) == 0
    assert pending
    registry.clear()
    assert _sync(registry, port=port, pending=pending, target=2.0, now=1.0) == 0
    assert not pending


class _RecordingFrameRatePort:
    def __init__(self, registry: WebWindowRegistry) -> None:
        self.registry = registry
        self.calls: list[tuple[str, float | None, int]] = []

    def update_visible_session_frame_rate(
        self,
        session_id: str,
        *,
        display_refresh_hz: float | None,
        cef_target_fps: int,
    ) -> WebSessionInfo:
        self.calls.append((session_id, display_refresh_hz, cef_target_fps))
        record = self.registry.list_records()[0]
        return replace(
            _session_result(
                session_id=session_id,
                rect=record.rect,
                css_viewport_size=record.viewport,
                pixel_size=record.pixel_size,
                scale_factor=record.scale_factor,
                status=WebSessionStatus.RUNNING,
            ),
            display_refresh_hz=display_refresh_hz,
            cef_target_fps=cef_target_fps,
        )


class _MismatchedFrameRatePort(_RecordingFrameRatePort):
    @override
    def update_visible_session_frame_rate(
        self,
        session_id: str,
        *,
        display_refresh_hz: float | None,
        cef_target_fps: int,
    ) -> WebSessionInfo:
        session = super().update_visible_session_frame_rate(
            session_id,
            display_refresh_hz=display_refresh_hz,
            cef_target_fps=cef_target_fps,
        )
        return replace(session, display_refresh_hz=60.0)


def test_refresh_watcher_updates_surface_after_two_stable_samples(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path, display_scale=1.5)
    port = _RecordingFrameRatePort(registry)
    pending: dict[str, _PendingDisplayRefresh] = {}

    for expected_updates in (0, 1):
        assert (
            sync_display_refresh_windows(
                registry=registry,
                refresh_for_window=lambda _pointer: 120.0,
                frame_rate_port=port,
                pending=pending,
            )
            == expected_updates
        )

    assert port.calls == [("session-scale", 120.0, 120)]
    record = registry.list_records()[0]
    assert record.display_refresh_hz == 120.0
    assert record.cef_target_fps == 120
    # Explicit DPI scale does not opt a window out of refresh-rate following.
    assert record.scale_factor == 1.5


def test_refresh_watcher_keeps_registry_when_runtime_returns_mismatched_truth(tmp_path: Path) -> None:
    registry = _watched_registry(tmp_path, display_scale=1.5)
    before = registry.list_records()[0]
    port = _MismatchedFrameRatePort(registry)
    pending: dict[str, _PendingDisplayRefresh] = {}

    for _ in range(2):
        assert (
            sync_display_refresh_windows(
                registry=registry,
                refresh_for_window=lambda _pointer: 120.0,
                frame_rate_port=port,
                pending=pending,
            )
            == 0
        )

    assert len(port.calls) == 1
    record = registry.list_records()[0]
    assert record.display_refresh_hz == before.display_refresh_hz
    assert record.cef_target_fps == before.cef_target_fps


@pytest.mark.parametrize("multiplier", [0.0, -1.0, math.inf, math.nan, True])
def test_scale_intent_rejects_invalid_values_without_changing_geometry(tmp_path: Path, multiplier: float) -> None:
    from nexus_web.host.window.display_scale import WebHostDisplayScaleState, set_web_window_scale_multiplier

    registry = _watched_registry(tmp_path)
    before = registry.list_records()
    state = WebHostDisplayScaleState()
    with pytest.raises(WebSessionError):
        set_web_window_scale_multiplier(
            registry=registry, session_id="session-scale", multiplier=multiplier, state=state
        )
    assert registry.list_records() == before
    assert not state.multipliers


@pytest.mark.parametrize("status", [WebSessionStatus.RUNNING, WebSessionStatus.ERROR])
def test_position_during_pending_scale_keeps_current_geometry_and_scale_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: WebSessionStatus
) -> None:
    from nexus_web import host
    from nexus_web.host.window import display_scale
    from nexus_web.provider import local_endpoint
    from nexus_web.runtime.gateway import sessions

    registry = _watched_registry(tmp_path)
    state = display_scale.WebHostDisplayScaleState()
    port = _RecordingGeometryPort(result_status=status)
    monkeypatch.setattr(host, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(display_scale, "_process_display_scale_state", state)

    def no_timer(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(display_scale, "ensure_web_host_display_scale_watcher", no_timer)
    monkeypatch.setattr(sessions, "update_visible_session_geometry", port.update_visible_session_geometry)

    def current_session(_session_id: str) -> WebSessionInfo:
        record = registry.list_records()[0]
        return _session_result(
            session_id="session-scale",
            rect=record.rect,
            css_viewport_size=record.viewport,
            pixel_size=record.pixel_size,
            scale_factor=record.scale_factor,
            status=WebSessionStatus.RUNNING,
        )

    monkeypatch.setattr(sessions, "get_session", current_session)
    for now in (0.0, 0.2, 0.5, 1.0, 2.0):
        local_endpoint._dispatch_runtime(
            "runtime_session_set_scale_multiplier", {"session_id": "session-scale", "multiplier": 1.25}
        )
        if now == 0.2:
            local_endpoint._dispatch_runtime(
                "runtime_session_set_position", {"session_id": "session-scale", "manual_position": (45.0, 65.0)}
            )
            # Position commands preserve the old backing size while the resize is pending.
            assert port.calls[-1][3] == WebBackingPixelSize(300, 200)
        sync_auto_display_scale_windows(
            registry=registry,
            scale_for_window=lambda _pointer: 1.6,
            geometry_port=port,
            pending=state.pending,
            multipliers=state.multipliers,
            now_monotonic=now,
        )
    record = registry.list_records()[0]
    assert record.auto_display_scale
    assert state.multipliers == {"session-scale": 1.25}
    if status is WebSessionStatus.RUNNING:
        assert record.scale_factor == 2.0
        assert (record.rect.x, record.rect.y) == (45, 65)
        assert len(port.calls) == 2  # One move, one resize, despite repeated intent delivery.
    else:
        assert record.scale_factor == 1.0 and record.manual_position is None


def test_rescale_keeps_drag_flushed_at_the_input_barrier(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.host.input.pointer import scheduling

    registry = _watched_registry(tmp_path)
    port = _RecordingGeometryPort()
    pending: dict[str, _PendingDisplayScale] = {}

    def flush(*_args: object, **_kwargs: object) -> None:
        record = registry.list_records()[0]
        registry.update_rect(
            plugin_id=record.plugin_id,
            window_key=record.window_key,
            rect=replace(record.rect, x=75, y=90),
            manual_position=(75.0, 90.0),
        )

    monkeypatch.setattr(scheduling, "flush_pending_web_pointer_ordering_barrier", flush)
    _sync(registry, port=port, pending=pending, target=1.6, now=0.0)
    assert _sync(registry, port=port, pending=pending, target=1.6, now=1.0) == 1
    assert (port.calls[0][1].x, port.calls[0][1].y) == (75, 90)
    assert registry.list_records()[0].manual_position == (75.0, 90.0)


def test_hidden_auto_fit_restore_uses_current_scale_bounds_and_original_preference(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web import backend
    from nexus_web.host.window import display_scale, surface_geometry, titlebar_recovery
    from nexus_web.host.window.titlebar_recovery import WebTitlebarContainerRect
    from nexus_web.runtime.gateway import sessions

    registry = _watched_registry(tmp_path)
    record = registry.list_records()[0]
    registry.set_resize_policy(record, web.window_size((300, 200), minimum=(100, 80), auto_fit=True))
    registry.set_hidden(record, True)
    monkeypatch.setattr(display_scale, "get_web_window_registry", lambda: registry)

    def current_scale(window_pointer: int | None = None) -> float:
        return 2.0

    monkeypatch.setattr(backend, "current_web_window_display_scale", current_scale)
    container = WebTitlebarContainerRect(0, 0, 200, 180)

    def container_for_record(_record: object, *, resize_policy: object = None) -> WebTitlebarContainerRect:
        return container

    monkeypatch.setattr(titlebar_recovery, "record_recovery_container", container_for_record)

    resize_pending = False

    def no_pending(_session_id: str) -> bool:
        return resize_pending

    def no_screen_sync(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(sessions, "visible_resize_pending", no_pending)
    monkeypatch.setattr(surface_geometry, "sync_helper_surface_geometry", no_screen_sync)
    port = _RecordingGeometryPort()

    def update(
        _self: object,
        session_id: str,
        *,
        rect: WebWindowRect,
        css_viewport_size: WebViewportSize,
        pixel_size: WebBackingPixelSize,
        scale_factor: float,
    ) -> WebSessionInfo:
        return port.update_visible_session_geometry(
            session_id, rect=rect, css_viewport_size=css_viewport_size, pixel_size=pixel_size, scale_factor=scale_factor
        )

    monkeypatch.setattr(display_scale.GatewayWebHostDisplayScaleGeometryPort, "update_visible_session_geometry", update)
    restored = display_scale.restore_auto_fit_window(record)
    assert restored.viewport == WebViewportSize(100, 80)
    assert restored.scale_factor == 2.0 and restored.hidden
    assert registry.preferred_viewport(restored) == WebViewportSize(300, 200)
    container = WebTitlebarContainerRect(0, 0, 1000, 800)
    restored = display_scale.restore_auto_fit_window(restored)
    assert restored.viewport == WebViewportSize(300, 200)

    # A resize may finish after release and after the available space changes.
    from nexus_web.host.input.pointer import runtime as pointer_runtime
    from nexus_web.host.window import registry as registry_module

    registry.set_hidden(restored, False)
    registry.set_resize_policy(restored, web.window_size((300, 200), minimum=(100, 80), auto_fit=True, resizable=True))
    monkeypatch.setattr(registry_module, "get_web_window_registry", lambda: registry)
    monkeypatch.setattr(pointer_runtime, "sync_helper_surface_geometry", no_screen_sync)
    container = WebTitlebarContainerRect(0, 0, 200, 180)
    resize_pending = True
    pending: dict[str, _PendingDisplayScale] = {}

    def tick(now: float) -> int:
        return sync_auto_display_scale_windows(
            registry=registry,
            scale_for_window=current_scale,
            geometry_port=display_scale.GatewayWebHostDisplayScaleGeometryPort(),
            pending=pending,
            now_monotonic=now,
        )

    assert tick(0) == tick(1) == 0
    assert registry.list_records()[0].viewport == WebViewportSize(300, 200)
    late = port.update_visible_session_geometry(
        restored.session_id or "",
        rect=replace(restored.rect, width=500),
        css_viewport_size=WebViewportSize(250, 200),
        pixel_size=replace(restored.pixel_size, width=500),
        scale_factor=2.0,
    )
    pointer_port = pointer_runtime.GatewayWebHostPointerPort()
    pointer_port._apply_acknowledged_resize(late, direction=(1, 0))
    assert registry.preferred_viewport(restored) == WebViewportSize(250, 200)
    resize_pending = False
    assert tick(2) == 0 and tick(3) == 1
    assert registry.list_records()[0].viewport == WebViewportSize(100, 80)
    assert registry.preferred_viewport(restored) == WebViewportSize(250, 200)
    container = WebTitlebarContainerRect(0, 0, 1000, 800)
    assert tick(4) == 0 and tick(5) == 1
    assert registry.list_records()[0].viewport == WebViewportSize(250, 200)
    registry.close(plugin_id=record.plugin_id, window_key=record.window_key)
    reopened = registry.register(replace(record, session_id="reopened"))
    registry.set_resize_policy(reopened, web.window_size((300, 200), auto_fit=True))
    pointer_port._apply_acknowledged_resize(late, direction=(1, 0))
    assert registry.list_records()[0] == reopened
    assert registry.preferred_viewport(reopened) == WebViewportSize(300, 200)
