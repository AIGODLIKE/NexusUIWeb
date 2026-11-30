from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web import web
from nexus_web.cef.args import HelperSurfaceLaunch
from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebHelperStatus,
    WebRuntimePackageInfo,
)
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.contracts.native_surface import WebSlotStartResult
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect, WebWindowSpec
from nexus_web.host import clear_web_window_records, plan_web_window_session, reset_web_host_pointer_state
from nexus_web.host.window.display_scale import _PendingDisplayScale, sync_auto_display_scale_windows
from nexus_web.host.window.registry import WebWindowRegistry
from nexus_web.native.abi import NativeTeardownStatus
from nexus_web.native.bridge import NativeBridgeCheckResult
from nexus_web.native.platforms import NativeBridgePlatform
from nexus_web.runtime.availability.package.result import RuntimePackageCheck
from nexus_web.runtime.geometry import WebSessionGeometry, expected_web_window_pixel_size
from nexus_web.runtime.helper.control_dispatcher import HelperControlAckCompletion
from nexus_web.runtime.helper.page_faults import PageFault
from nexus_web.runtime.helper.ports import HelperLeasePort, HelperSessionRegistryPort
from nexus_web.runtime.helper.registry import HelperSessionCloseResult
from nexus_web.runtime.session.refresh_budget import RefreshBudget
from nexus_web.runtime.session.state import transitions
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.surface.native_bridge import SurfaceBridgeCoordinator
from nexus_web.runtime.session.surface.timing import VisibleSurfaceTiming
from nexus_web.runtime.session.visible import geometry_sync, surface_transactions
from nexus_web.runtime.session.visible.startup import PreparedSessionStartup, SessionStartupCoordinator
from nexus_web.runtime.session.visible.state import VisibleSessionState
from nexus_web.runtime.session.visible.surface_transactions import VisibleSurfaceTransactions
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.source.resource_resolver import clear_web_resource_roots, register_web_resource_root
from qa.tests.runtime._runtime_fixtures import _available_runtime_package
from qa.tests.runtime._runtime_test_state import reset_lifecycle_state


@pytest.fixture(autouse=True)
def clear_lifecycle_test_state() -> None:
    reset_lifecycle_state()
    clear_web_window_records()
    reset_web_host_pointer_state()
    clear_web_resource_roots()


def _helper(status: WebHelperStatus) -> WebHelperProcessInfo:
    return WebHelperProcessInfo(
        status=status,
        pid=42,
        executable="helper",
        working_dir="/tmp",
        data_root="/tmp",
        started_at_monotonic=1.0,
        last_exit_code=1 if status is not WebHelperStatus.RUNNING else None,
        restart_count=1 if status is not WebHelperStatus.RUNNING else 0,
        message="running" if status is WebHelperStatus.RUNNING else "failed",
    )


class _FakeTiming:
    def __init__(self) -> None:
        self.open_begins: list[str] = []
        self.slot_readies: list[str] = []
        self.session_errors: list[str] = []
        self.surface_closed: list[str] = []

    def mark_visible_open_begin(self, session: WebSessionInfo) -> None:
        self.open_begins.append(session.session_id)

    def mark_native_slot_ready(self, session: WebSessionInfo, *, slot_id: int, message: str) -> None:
        del slot_id, message
        self.slot_readies.append(session.session_id)

    def mark_session_error(self, session: WebSessionInfo, *, code: WebSessionErrorCode, message: str) -> None:
        del code, message
        self.session_errors.append(session.session_id)

    def mark_surface_closed(self, session: WebSessionInfo) -> None:
        self.surface_closed.append(session.session_id)


class _FakeHelperPort:
    def __init__(
        self,
        *,
        resize_status: WebHelperStatus = WebHelperStatus.RUNNING,
        frame_rate_status: WebHelperStatus = WebHelperStatus.RUNNING,
    ) -> None:
        self.resize_status = resize_status
        self.frame_rate_status = frame_rate_status
        self.resize_calls: list[tuple[str, HelperSurfaceLaunch]] = []
        self.frame_rate_calls: list[tuple[str, int]] = []
        self.creation_result: SimpleNamespace | None = SimpleNamespace(ok=True, message="created")
        self.resize_result: HelperControlAckCompletion | None = None

    def owns_page_fault(self, fault: PageFault) -> bool:
        return fault.epoch == 42 and fault.surface_sequence == 1

    def surface_creation_result(self, surface_id: str) -> SimpleNamespace | None:
        return self.creation_result

    def resize_surface(self, surface_id: str, surface: HelperSurfaceLaunch) -> WebHelperProcessInfo:
        self.resize_calls.append((surface_id, surface))
        return _helper(self.resize_status)

    def request_visible_resize(self, surface: HelperSurfaceLaunch) -> WebHelperProcessInfo:
        return self.resize_surface(surface.surface_id, surface)

    def take_visible_resize(self, surface: HelperSurfaceLaunch) -> HelperControlAckCompletion | None:
        result, self.resize_result = self.resize_result, None
        return result

    def update_surface_frame_rate(self, surface_id: str, fps: int) -> WebHelperProcessInfo:
        self.frame_rate_calls.append((surface_id, fps))
        return _helper(self.frame_rate_status)


class _FakeWebUIPump:
    def __init__(self) -> None:
        self.cleared: list[tuple[str, str]] = []

    def clear_session(
        self, session: WebSessionInfo, helper: object, *, reason: str, emit_lifecycle: bool = True
    ) -> None:
        del helper
        self.cleared.append((session.session_id, reason))


class _FakeRegistry:
    def __init__(
        self,
        *,
        failures: tuple[SimpleNamespace, ...] = (),
        ensure_status: WebHelperStatus = WebHelperStatus.RUNNING,
    ) -> None:
        self.failures = failures
        self.ensure_status = ensure_status
        self.closed: list[str] = []
        self.launches: list[tuple[WebSessionInfo, HelperSurfaceLaunch]] = []
        self.idle_stops: int = 0
        self.faults: list[PageFault] = []
        self.fault_reads = 0
        self.acknowledged: list[PageFault] = []
        self.retain_acknowledged_faults = False
        self.helper_port = _FakeHelperPort()

    def sync(self) -> tuple[SimpleNamespace, ...]:
        return self.failures

    def close_session(self, session_id: str, *, surface_id: str) -> HelperSessionCloseResult:
        del surface_id
        self.closed.append(session_id)
        return HelperSessionCloseResult(close_status="complete")

    def poll_session_close(self, session_id: str) -> str:
        del session_id
        return "complete"

    def stop_idle_helpers(self) -> tuple[WebHelperProcessInfo, ...]:
        self.idle_stops += 1
        return ()

    def begin_stop_idle_helpers(self) -> int:
        self.idle_stops += 1
        return 0

    def poll_stopping_helpers(self) -> int:
        return 0

    def read_page_faults(self) -> tuple[PageFault, ...]:
        self.fault_reads += 1
        return tuple(self.faults)

    def acknowledge_page_fault(self, fault: PageFault) -> None:
        self.acknowledged.append(fault)
        if not self.retain_acknowledged_faults and fault in self.faults:
            self.faults.remove(fault)

    def has_stopping_helpers(self) -> bool:
        return False

    def helper_for_session(self, session_id: str) -> _FakeHelperPort | None:
        del session_id
        return self.helper_port

    def ensure_for_session(
        self,
        session: WebSessionInfo,
        package: WebRuntimePackageInfo,
        *,
        surface: HelperSurfaceLaunch,
    ) -> WebHelperProcessInfo:
        del package
        self.launches.append((session, surface))
        return _helper(self.ensure_status)


class _FakeBridge:
    def __init__(
        self,
        *,
        stop_statuses: tuple[NativeTeardownStatus, ...] = (),
        teardown_statuses: tuple[NativeTeardownStatus, ...] = (),
        slot_start_statuses: tuple[NativeTeardownStatus, ...] = (),
        shutdown_statuses: tuple[NativeTeardownStatus, ...] = (),
        symbols_match: bool = True,
        start_slot_ok: bool = True,
    ) -> None:
        self.stop_statuses = list(stop_statuses)
        self.teardown_statuses = list(teardown_statuses)
        self.slot_start_statuses = list(slot_start_statuses)
        self.shutdown_statuses = list(shutdown_statuses)
        self.symbols_match = symbols_match
        self.start_slot_ok = start_slot_ok
        self.stop_calls: list[int] = []
        self.shutdown_calls: int = 0
        self.shutdown_status: NativeTeardownStatus | None = None
        self.reset_calls: list[str | None] = []
        self.start_calls: list[int] = []
        self.unavailable_slots: set[int] = set()
        self.teardown_scheduler = None

    def stop_slot(self, *, slot_id: int) -> NativeTeardownStatus:
        self.stop_calls.append(slot_id)
        status = self.stop_statuses.pop(0) if self.stop_statuses else NativeTeardownStatus.COMPLETE
        self._record_teardown_status(slot_id, status)
        return status

    def slot_teardown_status(self, *, slot_id: int) -> NativeTeardownStatus:
        status = self.teardown_statuses.pop(0) if self.teardown_statuses else NativeTeardownStatus.COMPLETE
        self._record_teardown_status(slot_id, status)
        return status

    def shutdown_bridge(self) -> NativeTeardownStatus:
        self.shutdown_calls += 1
        status = self.shutdown_statuses.pop(0) if self.shutdown_statuses else NativeTeardownStatus.COMPLETE
        if status is NativeTeardownStatus.COMPLETE:
            self.unavailable_slots.clear()
            self.shutdown_status = None
        else:
            self.shutdown_status = status
        return status

    def unavailable_slot_ids(self) -> frozenset[int]:
        return frozenset(self.unavailable_slots)

    def prepare_for_slot_start(self) -> NativeTeardownStatus:
        if self.slot_start_statuses:
            return self.slot_start_statuses.pop(0)
        if self.shutdown_status is not None:
            return self.shutdown_status
        return NativeTeardownStatus.COMPLETE

    def reset_draw_diagnostics(self, session_id: str | None = None) -> None:
        self.reset_calls.append(session_id)

    def loaded_bridge_matches_current_symbols(self, web_root: Path, layout: NativeBridgePlatform) -> bool:
        del web_root, layout
        return self.symbols_match

    def start_slot(
        self,
        *,
        web_root: Path,
        layout: NativeBridgePlatform,
        slot_id: int,
        frame_channel: object,
    ) -> WebSlotStartResult:
        del web_root, layout, frame_channel
        self.start_calls.append(slot_id)
        if not self.start_slot_ok:
            return WebSlotStartResult(ok=False, status=1, message="slot start failed")
        return WebSlotStartResult(ok=True, status=0, message="slot started")

    def _record_teardown_status(self, slot_id: int, status: NativeTeardownStatus) -> None:
        if status is NativeTeardownStatus.COMPLETE:
            self.unavailable_slots.discard(slot_id)
        else:
            self.unavailable_slots.add(slot_id)


class _FakeStartup:
    def __init__(self, layout: NativeBridgePlatform, package: WebRuntimePackageInfo) -> None:
        self.layout = layout
        self.package = package

    def prepare(
        self,
        request: WebSessionRequest,
        *,
        web_root: Path,
        ignore_duplicate_session_id: str | None = None,
    ) -> PreparedSessionStartup | WebSessionInfo:
        del ignore_duplicate_session_id
        del web_root
        return PreparedSessionStartup(
            request=request,
            layout=self.layout,
            runtime_package=RuntimePackageCheck(info=self.package, blocker_message=""),
        )

    def current_platform(self) -> NativeBridgePlatform | None:
        return self.layout

    def check_runtime_package(self, web_root: Path, layout: NativeBridgePlatform) -> RuntimePackageCheck:
        del web_root, layout
        return RuntimePackageCheck(info=self.package, blocker_message="")


class _FakeLifecycle:
    def __init__(self, helper: WebHelperProcessInfo) -> None:
        self.helper = helper

    def describe(self) -> WebHelperProcessInfo:
        return self.helper

    def ensure_running(self, package: WebRuntimePackageInfo, *, data_scope: object) -> WebHelperProcessInfo:
        del package, data_scope
        return self.helper


class _LifecycleHarness:
    def __init__(
        self,
        tmp_path: Path,
        *,
        bridge: _FakeBridge | None = None,
        registry: _FakeRegistry | None = None,
        startup: _FakeStartup | None = None,
        lifecycle: _FakeLifecycle | None = None,
        store: WebSessionStore | None = None,
    ) -> None:
        self.store = WebSessionStore() if store is None else store
        plan = plan_web_window_session(
            plugin_id="plugin.host",
            client_key="client.host",
            window_key="lifecycle",
            spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
            default_root=tmp_path,
        )
        # The real host registers the resource root when the window record is
        # created; mirror that step so surface assembly can resolve the root.
        root_id = plan.session_request.source.resource_root_id
        assert root_id is not None
        register_web_resource_root(
            client_key="client.host",
            plugin_id="plugin.host",
            root_id=root_id,
            root_path=tmp_path,
        )
        self.record = plan.record
        self.request = plan.session_request
        layout = NativeBridgePlatform(
            platform_name="test",
            arch="test",
            bridge_abi=8,
            bridge_filename="bridge",
        )
        package = _available_runtime_package(tmp_path)
        self.visible_state = VisibleSessionState()
        self.timing = _FakeTiming()
        self.pump = _FakeWebUIPump()
        self.registry = registry or _FakeRegistry()
        self.bridge = bridge or _FakeBridge()
        self.startup = startup or _FakeStartup(layout, package)
        self.lifecycle = lifecycle or _FakeLifecycle(_helper(WebHelperStatus.RUNNING))
        self.transactions = VisibleSurfaceTransactions(
            runtime_id="runtime-test",
            process_token=None,
            helper_lifecycle=cast(HelperLeasePort, self.lifecycle),
            helper_registry=cast(HelperSessionRegistryPort, self.registry),
            session_store=self.store,
            surface_bridge=cast(SurfaceBridgeCoordinator, self.bridge),
            visible_state=self.visible_state,
            startup=cast(SessionStartupCoordinator, self.startup),
            webui_pump=cast(WebUIEventPump, self.pump),
        )
        self.transactions.timing = cast(VisibleSurfaceTiming, self.timing)


def test_create_visible_session_runs_real_assembly(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)

    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    assert session.status is WebSessionStatus.WAITING_CREATE_ACK
    assert harness.visible_state.contains(session.session_id)
    assert harness.timing.open_begins == [session.session_id]
    assert harness.timing.slot_readies == [session.session_id]
    assert harness.bridge.start_calls == [session.slot.slot_id]
    assert harness.registry.closed == []


@pytest.mark.parametrize("use_window_key", [True, False])
def test_queued_window_identity_preserves_colons_and_merges_only_same_window(
    tmp_path: Path, use_window_key: bool
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    harness.bridge.shutdown_status = NativeTeardownStatus.PENDING
    harness.transactions.startup = SessionStartupCoordinator(
        session_store=harness.store,
        native_platform_resolver=lambda: harness.startup.layout,
        native_bridge_checker=lambda _root, _layout: NativeBridgeCheckResult(
            available=True, code="", message="", bridge_path=None
        ),
        runtime_package_resolver=harness.startup.check_runtime_package,
        native_symbol_resolver=lambda _root, _layout: None,
    )
    requests: list[WebSessionRequest] = []
    for plugin_id, key in (("a:b", "c"), ("a", "b:c"), ("a", "different")):
        plan = plan_web_window_session(
            plugin_id=plugin_id,
            client_key=key,
            window_key=key,
            spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
            default_root=tmp_path,
        )
        request = plan.session_request
        root_id = request.source.resource_root_id
        assert root_id is not None
        register_web_resource_root(client_key=key, plugin_id=plugin_id, root_id=root_id, root_path=tmp_path)
        requests.append(request if use_window_key else replace(request, window_key=None))

    sessions = [harness.transactions.create_visible_session(request, web_root=tmp_path) for request in requests]

    assert all(session.status is WebSessionStatus.STARTING_SLOT for session in sessions)
    assert len({session.session_id for session in sessions}) == 3
    updated = harness.transactions.create_visible_session(replace(requests[0], cef_target_fps=30), web_root=tmp_path)
    assert updated.session_id == sessions[0].session_id
    assert updated.cef_target_fps == 30
    assert harness.store.get_session(sessions[1].session_id) == sessions[1]
    assert harness.transactions._lifecycle.owned_session_ids() == tuple(session.session_id for session in sessions)

    harness.bridge.shutdown_status = None
    for session in sessions:
        harness.transactions._lifecycle.advance(valid_gpu_context=True)
        promoted = harness.store.get_session(session.session_id)
        assert promoted is not None
        assert promoted.status in {WebSessionStatus.WAITING_CREATE_ACK, WebSessionStatus.WAITING_FIRST_FRAME}
        assert promoted.plugin_id == session.plugin_id
        assert promoted.window_key == session.window_key
        harness.transactions.close_session(session.session_id)
    harness.transactions._lifecycle.advance(valid_gpu_context=True)
    assert harness.timing.slot_readies == [session.session_id for session in sessions]
    assert harness.transactions._lifecycle.owned_session_ids() == ()


def test_create_visible_session_returns_error_when_refresh_budget_is_full(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    budget = RefreshBudget(max_active=1)
    budget.acquire("existing-session")
    harness = _LifecycleHarness(tmp_path, store=WebSessionStore(refresh_budget=budget))

    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    assert session.status is WebSessionStatus.ERROR
    assert session.error_code is WebSessionErrorCode.REFRESH_BUDGET_EXCEEDED
    assert harness.transactions.visible_session_ids() == ()
    assert harness.bridge.start_calls == []


def test_create_session_creates_waiting(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)

    session = harness.transactions.create_session(harness.request, web_root=tmp_path)

    assert session.status is WebSessionStatus.WAITING_FIRST_FRAME
    assert harness.visible_state.contains(session.session_id) is False


def test_create_session_stops_when_bridge_shutdown_is_incomplete(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    bridge = _FakeBridge(slot_start_statuses=(NativeTeardownStatus.PENDING,))
    harness = _LifecycleHarness(tmp_path, bridge=bridge)

    session = harness.transactions.create_session(harness.request, web_root=tmp_path)

    assert session.status is WebSessionStatus.ERROR
    assert session.error_code is WebSessionErrorCode.NATIVE_BRIDGE_NOT_READY
    assert harness.visible_state.contains(session.session_id) is False


def test_create_visible_session_skips_native_unavailable_slot(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    bridge = _FakeBridge()
    bridge.unavailable_slots.add(0)
    harness = _LifecycleHarness(tmp_path, bridge=bridge)

    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    assert session.status is WebSessionStatus.WAITING_CREATE_ACK
    assert session.slot.slot_id == 1
    assert bridge.start_calls == [1]


def test_update_geometry_without_new_frame(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    geometry = WebSessionGeometry(
        rect=session.rect,
        css_viewport_size=session.css_viewport_size,
        pixel_size=session.pixel_size,
        scale_factor=session.scale_factor,
    )

    updated = harness.transactions.update_visible_session_geometry(session.session_id, geometry, web_root=tmp_path)

    assert updated.status is WebSessionStatus.WAITING_CREATE_ACK
    assert harness.registry.helper_port.resize_calls == []


def test_update_geometry_resizes_and_marks_error_on_failure(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    harness.registry.helper_port.resize_status = WebHelperStatus.CRASHED
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    css = WebViewportSize(
        width=session.css_viewport_size.width + 10,
        height=session.css_viewport_size.height,
    )
    pixel = expected_web_window_pixel_size(css, session.scale_factor)
    geometry = WebSessionGeometry(
        rect=WebWindowRect(x=session.rect.x, y=session.rect.y, width=pixel.width, height=pixel.height),
        css_viewport_size=css,
        pixel_size=pixel,
        scale_factor=session.scale_factor,
    )

    updated = harness.transactions.update_visible_session_geometry(session.session_id, geometry, web_root=tmp_path)

    assert updated.status is WebSessionStatus.ERROR
    resize_calls = harness.registry.helper_port.resize_calls
    assert len(resize_calls) == 1
    assert resize_calls[0][0] == session.surface_id
    assert resize_calls[0][1].frame_channel
    assert harness.timing.session_errors == [session.session_id]
    assert harness.registry.closed == [session.session_id]
    assert harness.bridge.stop_calls == []
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.bridge.stop_calls == [session.slot.slot_id]
    assert harness.visible_state.contains(session.session_id) is False


def test_update_geometry_resizes_successfully(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    css = WebViewportSize(
        width=session.css_viewport_size.width + 10,
        height=session.css_viewport_size.height,
    )
    pixel = expected_web_window_pixel_size(css, session.scale_factor)
    geometry = WebSessionGeometry(
        rect=WebWindowRect(x=session.rect.x, y=session.rect.y, width=pixel.width, height=pixel.height),
        css_viewport_size=css,
        pixel_size=pixel,
        scale_factor=session.scale_factor,
    )

    updated = harness.transactions.update_visible_session_geometry(session.session_id, geometry, web_root=tmp_path)

    assert updated.status is WebSessionStatus.WAITING_CREATE_ACK
    resize_calls = harness.registry.helper_port.resize_calls
    assert len(resize_calls) == 1
    assert resize_calls[0][0] == session.surface_id
    assert resize_calls[0][1].frame_channel
    assert updated.css_viewport_size == css
    assert harness.visible_state.contains(session.session_id)


@pytest.mark.parametrize("outcome", ["success", "failure", "closed"])
def test_interactive_resize_keeps_latest_target_until_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    monkeypatch.setattr(geometry_sync, "is_windows", lambda: True)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.prepare_visible_draw_ids(None)
    harness.store.activate_context(
        session.session_id,
        document_id="doc",
        context_token="token",
        url=session.source.value,
        trusted=True,
        helper_epoch=42,
    )
    ready = harness.store.mark_first_frame_ready(session.session_id, "initial frame")
    assert ready is not None
    helper = harness.registry.helper_port
    applied: list[WebSessionInfo] = []
    targets = (110, 115, 125)
    acknowledged_targets: list[int] = []

    for width in targets:

        def on_applied(info: WebSessionInfo, requested_width: int = width) -> None:
            applied.append(info)
            acknowledged_targets.append(requested_width)

        css = replace(session.css_viewport_size, width=width)
        pixel = expected_web_window_pixel_size(css, session.scale_factor)
        geometry = WebSessionGeometry(
            rect=replace(session.rect, width=pixel.width, height=pixel.height),
            css_viewport_size=css,
            pixel_size=pixel,
            scale_factor=session.scale_factor,
        )
        assert (
            harness.transactions.update_visible_session_geometry(
                session.session_id, geometry, web_root=tmp_path, on_resize_applied=on_applied
            )
            == ready
        )

    harness.transactions._geometry.advance_interactive_resizes()
    assert applied == []
    assert len(helper.resize_calls) == 1

    if outcome != "success":
        if outcome == "closed":
            harness.transactions.close_session(session.session_id)
        helper.resize_result = HelperControlAckCompletion(ok=outcome == "closed", message="resize result")
        harness.transactions._geometry.advance_interactive_resizes()
        assert applied == []
        assert len(helper.resize_calls) == 1
        assert session.session_id not in harness.visible_state.pending_resizes
        current = harness.store.get_session(session.session_id)
        assert current is not None
        assert current.status is (WebSessionStatus.CLOSED if outcome == "closed" else WebSessionStatus.ERROR)
        return

    for width, sent in ((targets[0], 1), (targets[-1], 2)):
        helper.resize_result = HelperControlAckCompletion(ok=True, message="resized")
        harness.transactions._geometry.advance_interactive_resizes()
        assert applied[-1].css_viewport_size.width == width
        assert acknowledged_targets[-1] == width
        assert applied[-1].surface_id == session.surface_id
        assert len(helper.resize_calls) == sent
        harness.transactions._geometry.advance_interactive_resizes()
        assert len(helper.resize_calls) == sent
        harness.store.mark_first_frame_ready(session.session_id, "resized frame")
        harness.transactions._geometry.advance_interactive_resizes()
        assert len(helper.resize_calls) == 2

    assert session.session_id not in harness.visible_state.pending_resizes

    # A queued target can finish with the sent size but a newer position.
    completed: list[str] = []
    css = replace(session.css_viewport_size, width=140)
    pixel = expected_web_window_pixel_size(css, session.scale_factor)
    geometry = WebSessionGeometry(
        rect=replace(session.rect, width=pixel.width, height=pixel.height),
        css_viewport_size=css,
        pixel_size=pixel,
        scale_factor=session.scale_factor,
    )
    harness.transactions.update_visible_session_geometry(
        session.session_id, geometry, web_root=tmp_path, on_resize_applied=lambda _info: completed.append("sent")
    )
    target = replace(geometry, rect=replace(geometry.rect, x=geometry.rect.x + 10))
    harness.transactions.update_visible_session_geometry(
        session.session_id, target, web_root=tmp_path, on_resize_applied=lambda _info: completed.append("target")
    )
    helper.resize_result = HelperControlAckCompletion(ok=True, message="resized")
    harness.transactions._geometry.advance_interactive_resizes()
    assert completed == ["sent"]
    harness.store.mark_first_frame_ready(session.session_id, "resized frame")
    harness.transactions._geometry.advance_interactive_resizes()
    assert completed == ["sent", "target"]
    current = harness.store.get_session(session.session_id)
    assert current is not None and current.rect == target.rect
    assert session.session_id not in harness.visible_state.pending_resizes


def test_close_session_cancels_pending_rebuild(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(stop_statuses=(NativeTeardownStatus.COMPLETE,)))
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    rebuilt = harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")
    assert rebuilt.status is WebSessionStatus.WAITING_CREATE_ACK

    closed = harness.transactions.close_session(session.session_id)

    assert closed.status is WebSessionStatus.CLOSED
    assert harness.transactions.visible_session_ids() == ()
    assert harness.registry.closed == [session.session_id, session.session_id]
    assert harness.bridge.stop_calls == []
    assert harness.bridge.shutdown_calls == 0

    harness.transactions.prepare_visible_draw_ids(None)

    assert harness.bridge.stop_calls == [session.slot.slot_id]
    assert harness.bridge.shutdown_calls == 0
    assert harness.registry.idle_stops == 1
    assert harness.timing.surface_closed == [session.session_id]


def test_close_session_for_file_switch_cancels_pending(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(stop_statuses=(NativeTeardownStatus.PENDING,)))
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")

    closed = harness.transactions.close_session_for_file_switch(session.session_id)

    assert closed.status is WebSessionStatus.CLOSED
    assert harness.registry.closed == [session.session_id, session.session_id]
    assert harness.bridge.shutdown_calls == 0
    assert harness.registry.idle_stops == 0


def test_stop_visible_slots_cancels_pending(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(stop_statuses=(NativeTeardownStatus.PENDING,)))
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")

    harness.transactions.stop_visible_slots()

    assert harness.visible_state.is_empty()
    assert harness.bridge.stop_calls == []
    assert harness.transactions.needs_lifecycle_draw_context() is True


@pytest.mark.parametrize("success", [True, False])
def test_creation_completion_advances_or_cleans_the_visible_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, success: bool
) -> None:

    now = [10.0]
    monkeypatch.setattr(surface_transactions.time, "monotonic", lambda: now[0])
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    port = _FakeHelperPort()
    port.creation_result = None
    registry = _FakeRegistry()
    registry.helper_port = port
    harness = _LifecycleHarness(tmp_path, registry=registry)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    now[0] += 1.0
    pending = harness.transactions.get_session(session.session_id)
    assert pending is not None and pending.status is WebSessionStatus.WAITING_CREATE_ACK
    port.creation_result = SimpleNamespace(ok=success, message="creation result")
    now[0] += 1.0
    completed = harness.transactions.get_session(session.session_id)
    assert completed is not None
    if success:
        assert completed.status is WebSessionStatus.WAITING_FIRST_FRAME
        assert harness.registry.closed == []
    else:
        assert completed.status is WebSessionStatus.ERROR
        assert harness.registry.closed == [session.session_id]
        assert harness.pump.cleared == [(session.session_id, "disconnected")]
        harness.transactions.prepare_visible_draw_ids(None)
        assert harness.bridge.stop_calls == [session.slot.slot_id]
        assert harness.visible_state.is_empty()


def test_mark_visible_session_error_compensates_full(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    marked = harness.transactions.mark_visible_session_error(
        session.session_id,
        code=WebSessionErrorCode.HELPER_UNAVAILABLE,
        message="helper died",
    )

    assert marked.status is WebSessionStatus.ERROR
    assert harness.timing.session_errors == [session.session_id]
    assert harness.pump.cleared == [(session.session_id, "disconnected")]
    assert harness.registry.closed == [session.session_id]
    assert harness.bridge.stop_calls == []
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.bridge.stop_calls == [session.slot.slot_id]
    assert harness.bridge.reset_calls == [session.session_id]
    assert harness.visible_state.is_empty()


def test_mark_stale_bridge_visible_sessions_marks_existing_error(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    harness.transactions.mark_stale_bridge_visible_sessions(message="stale")

    marked = harness.store.get_session(session.session_id)
    assert marked is not None
    assert marked.status is WebSessionStatus.ERROR
    assert harness.timing.session_errors == [session.session_id]
    assert harness.bridge.shutdown_calls == 0

    harness.transactions.prepare_visible_draw_ids(None)

    assert harness.bridge.shutdown_calls == 1


def test_create_visible_session_clears_stale_bridge_symbols(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(symbols_match=False))

    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    assert session.status is WebSessionStatus.WAITING_CREATE_ACK
    assert harness.bridge.shutdown_calls == 1


@pytest.mark.parametrize(
    "slot_start_status",
    [NativeTeardownStatus.PENDING, NativeTeardownStatus.TERMINAL],
)
def test_create_visible_session_stops_when_bridge_shutdown_is_incomplete(
    tmp_path: Path,
    slot_start_status: NativeTeardownStatus,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    bridge = _FakeBridge(slot_start_statuses=(slot_start_status,))
    harness = _LifecycleHarness(tmp_path, bridge=bridge)

    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    expected_status = (
        WebSessionStatus.STARTING_SLOT if slot_start_status is NativeTeardownStatus.PENDING else WebSessionStatus.ERROR
    )
    assert session.status is expected_status
    if slot_start_status is NativeTeardownStatus.TERMINAL:
        assert session.error_code is WebSessionErrorCode.NATIVE_BRIDGE_NOT_READY
    assert bridge.start_calls == []
    assert bridge.shutdown_calls == 0


@pytest.mark.parametrize(
    "shutdown_status",
    [NativeTeardownStatus.PENDING, NativeTeardownStatus.TERMINAL],
)
def test_create_visible_session_stops_when_stale_bridge_teardown_is_incomplete(
    tmp_path: Path,
    shutdown_status: NativeTeardownStatus,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    bridge = _FakeBridge(
        symbols_match=False,
        shutdown_statuses=(shutdown_status,),
    )
    harness = _LifecycleHarness(tmp_path, bridge=bridge)

    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    expected_status = (
        WebSessionStatus.STARTING_SLOT if shutdown_status is NativeTeardownStatus.PENDING else WebSessionStatus.ERROR
    )
    assert session.status is expected_status
    if shutdown_status is NativeTeardownStatus.TERMINAL:
        assert session.error_code is WebSessionErrorCode.NATIVE_BRIDGE_NOT_READY
    assert bridge.start_calls == []
    assert bridge.shutdown_calls == 1


def test_mark_stale_bridge_visible_sessions_removes_missing(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    harness.visible_state.add("ghost-session")

    harness.transactions.mark_stale_bridge_visible_sessions(message="stale")

    assert harness.visible_state.is_empty()
    assert harness.bridge.reset_calls == ["ghost-session"]
    assert harness.bridge.shutdown_calls == 1


def test_helper_sync_failure_marks_sessions_unavailable(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.store.create_waiting_session(harness.request)
    harness.registry.failures = (SimpleNamespace(session_id=session.session_id, message="sync lost"),)

    listed = harness.transactions.list_sessions()

    assert listed
    assert harness.timing.session_errors == [session.session_id]
    marked = harness.store.get_session(session.session_id)
    assert marked is not None
    assert marked.status is WebSessionStatus.ERROR


def test_terminal_helper_sync_does_not_fail_a_lifecycle_owned_queued_session(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    bridge = _FakeBridge(slot_start_statuses=(NativeTeardownStatus.PENDING,))
    harness = _LifecycleHarness(tmp_path, bridge=bridge)
    queued = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    assert queued.status is WebSessionStatus.STARTING_SLOT

    harness.transactions.sync_sessions_with_helper(_helper(WebHelperStatus.STOPPED))

    retained = harness.store.get_session(queued.session_id)
    assert retained is not None
    assert retained.status is WebSessionStatus.STARTING_SLOT
    assert queued.session_id in harness.transactions._lifecycle.owned_session_ids()


def test_prepare_visible_draw_ids_discards_terminal_session(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.store.mark_session_error(
        session.session_id,
        code=WebSessionErrorCode.GPU_IMPORT_FAILED,
        message="gpu lost",
    )

    visible = harness.transactions.prepare_visible_draw_ids(None)

    assert visible == ()
    assert harness.visible_state.is_empty()
    assert harness.transactions.prepare_visible_draw_ids(("ghost-session",)) == ()


@pytest.mark.parametrize("read_before_draw", [False, True])
def test_draw_and_adjacent_status_reads_share_one_helper_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, read_before_draw: bool
) -> None:

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    now = [100.0]
    monkeypatch.setattr(surface_transactions.time, "monotonic", lambda: now[0])
    if read_before_draw:
        assert harness.transactions.get_session("absent") is None

    assert harness.transactions.prepare_visible_draw_ids(None) == ()
    assert harness.transactions.session_summary().sessions == ()
    assert harness.transactions.list_active_sessions() == ()
    assert harness.registry.fault_reads == 1

    now[0] += 0.003
    assert harness.transactions.get_session("absent") is None
    assert harness.registry.fault_reads == 1
    now[0] += 0.002
    assert harness.transactions.get_session("absent") is None
    assert harness.registry.fault_reads == 2


def test_slow_helper_scan_reuses_completed_result_and_blocks_nested_scan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    now = [100.0]
    monkeypatch.setattr(surface_transactions.time, "monotonic", lambda: now[0])

    def slow_sync() -> tuple[SimpleNamespace, ...]:
        now[0] += 0.010
        assert harness.transactions.get_session("absent") is None
        return ()

    monkeypatch.setattr(harness.registry, "sync", slow_sync)
    assert harness.transactions.get_session("absent") is None
    now[0] += 0.002
    assert harness.transactions.prepare_visible_draw_ids(None) == ()
    assert harness.registry.fault_reads == 1

    harness.transactions.advance_lifecycle_in_draw_context()
    assert harness.registry.fault_reads == 2


def test_failed_forced_sync_invalidates_a_recent_success(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    monkeypatch.setattr(surface_transactions.time, "monotonic", lambda: 100.0)
    harness.transactions.get_session("absent")
    calls = 0

    def fail_once() -> tuple[SimpleNamespace, ...]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("Transient helper read failure")
        return ()

    monkeypatch.setattr(harness.registry, "sync", fail_once)
    with pytest.raises(RuntimeError, match="Transient helper read failure"):
        harness.transactions.advance_lifecycle_in_draw_context()
    assert harness.transactions.get_session("absent") is None
    assert calls == 2


def test_update_frame_rate_applies(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    updated = harness.transactions.update_visible_session_frame_rate(
        session.session_id,
        display_refresh_hz=60.0,
        cef_target_fps=60,
    )

    assert updated.cef_target_fps == 60
    assert harness.registry.helper_port.frame_rate_calls == [(session.surface_id, 60)]
    assert harness.visible_state.contains(session.session_id)


def test_rebuild_terminal_teardown_converges_without_repeat_cleanup(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(stop_statuses=(NativeTeardownStatus.TERMINAL,)))
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)

    rebuilt = harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")

    assert rebuilt.status is WebSessionStatus.WAITING_CREATE_ACK
    assert harness.bridge.stop_calls == []
    harness.transactions.prepare_visible_draw_ids(None)
    marked = harness.store.get_session(session.session_id)
    assert marked is not None
    assert marked.status is WebSessionStatus.ERROR
    assert harness.pump.cleared == [(session.session_id, "disconnected")]
    assert harness.registry.closed == [session.session_id]
    assert harness.bridge.stop_calls == [session.slot.slot_id]
    assert harness.timing.session_errors == [session.session_id]
    assert harness.visible_state.is_empty()


def test_continue_pending_terminal_converges_without_repeat_cleanup(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(
        tmp_path,
        bridge=_FakeBridge(
            stop_statuses=(NativeTeardownStatus.PENDING,),
            teardown_statuses=(NativeTeardownStatus.TERMINAL,),
        ),
    )
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    rebuilt = harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")
    assert rebuilt.status is WebSessionStatus.WAITING_CREATE_ACK

    visible = harness.transactions.prepare_visible_draw_ids(None)
    assert visible == ()
    visible = harness.transactions.prepare_visible_draw_ids(None)

    assert visible == ()
    marked = harness.store.get_session(session.session_id)
    assert marked is not None
    assert marked.status is WebSessionStatus.ERROR
    assert harness.pump.cleared == [(session.session_id, "disconnected")]
    assert harness.registry.closed == [session.session_id]
    assert harness.bridge.stop_calls == [session.slot.slot_id]


def test_rebuild_assembly_failure_cleans_replacement_generation(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(stop_statuses=(NativeTeardownStatus.COMPLETE,)))
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.bridge.start_slot_ok = False

    rebuilt = harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")

    assert rebuilt.status is WebSessionStatus.WAITING_CREATE_ACK
    harness.transactions.prepare_visible_draw_ids(None)
    harness.transactions.prepare_visible_draw_ids(None)
    rebuilt_result = harness.store.get_session(session.session_id)
    assert rebuilt_result is not None

    assert rebuilt_result.status is WebSessionStatus.ERROR
    assert harness.pump.cleared == [(session.session_id, "disconnected")]
    assert harness.registry.closed == [session.session_id, session.session_id]
    assert harness.bridge.stop_calls == [session.slot.slot_id, session.slot.slot_id]
    assert harness.timing.session_errors == [session.session_id]


def test_rebuild_helper_failure_rolls_back_new_surface_only(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(stop_statuses=(NativeTeardownStatus.COMPLETE,)))
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.registry.ensure_status = WebHelperStatus.CRASHED

    rebuilt = harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")

    assert rebuilt.status is WebSessionStatus.WAITING_CREATE_ACK
    harness.transactions.prepare_visible_draw_ids(None)
    harness.transactions.prepare_visible_draw_ids(None)
    rebuilt_result = harness.store.get_session(session.session_id)
    assert rebuilt_result is not None

    assert rebuilt_result.status is WebSessionStatus.ERROR
    assert harness.pump.cleared == [(session.session_id, "disconnected")]
    assert harness.registry.closed == [session.session_id, session.session_id]
    assert harness.bridge.start_calls == [session.slot.slot_id, session.slot.slot_id]
    assert harness.bridge.stop_calls == [session.slot.slot_id, session.slot.slot_id]
    assert harness.timing.session_errors == [session.session_id]
    assert harness.visible_state.is_empty()


@pytest.mark.parametrize("close_first", [False, True])
def test_page_fault_waits_for_request_and_native_cleanup(tmp_path: Path, close_first: bool) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(
        tmp_path,
        bridge=_FakeBridge(
            stop_statuses=(NativeTeardownStatus.PENDING,),
            teardown_statuses=(NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE),
        ),
    )
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    if close_first:
        harness.transactions.close_session(session.session_id)
    fault = PageFault(42, 1, session.surface_id, "document", "initialization_failed", 1, 1)
    harness.registry.faults.append(fault)
    harness.transactions._last_helper_sync_monotonic = 0
    lifecycle = harness.transactions._lifecycle
    assert lifecycle._timer_tick() is not None
    assert harness.registry.acknowledged == []
    assert harness.pump.cleared
    assert not harness.visible_state.contains(session.session_id)
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.registry.acknowledged == []
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.registry.acknowledged == []
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.registry.acknowledged == [fault]
    assert lifecycle._timer_tick() is None
    if not close_first:
        retained = harness.store.get_session(session.session_id)
        assert retained is not None and "initialization_failed" in retained.message


def test_page_fault_on_quarantined_slot_is_not_acknowledged(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, bridge=_FakeBridge(stop_statuses=(NativeTeardownStatus.TERMINAL,)))
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    fault = PageFault(42, 1, session.surface_id, "document", "initialization_failed", 1, 1)
    harness.registry.faults.append(fault)
    harness.transactions._last_helper_sync_monotonic = 0
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.registry.acknowledged == []
    assert harness.transactions._lifecycle.has_pending_work()
    # Process exit ends observation without falsely reporting resource consumption.
    harness.registry.faults.clear()
    assert harness.transactions._lifecycle._timer_tick() is None


def test_page_fault_is_collected_after_all_windows_are_destroyed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.close_session(session.session_id)
    harness.transactions.prepare_visible_draw_ids(None)
    closed = harness.store.get_session(session.session_id)
    assert closed is not None and closed.status is WebSessionStatus.CLOSED
    updated_at = closed.updated_at_monotonic + 1.0
    monkeypatch.setattr(transitions.time, "monotonic", lambda: updated_at)
    fault = PageFault(42, 1, session.surface_id, "document", "initialization_failed", 1, 1)
    harness.registry.faults.append(fault)
    harness.transactions._last_helper_sync_monotonic = 0
    assert harness.transactions._lifecycle._timer_tick() is None
    assert harness.registry.acknowledged == [fault]
    assert harness.transactions.visible_session_ids() == ()
    failed = harness.store.get_session(session.session_id)
    assert failed is not None and failed.status is WebSessionStatus.CLOSED
    assert failed.error_code is WebSessionErrorCode.HELPER_UNAVAILABLE
    assert "initialization_failed" in failed.message
    assert failed.updated_at_monotonic == updated_at


def test_refresh_failure_before_new_context_event_ends_the_session(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.store.activate_context(
        session.session_id,
        document_id="old",
        context_token="old-token",
        url="file:///index.html",
        trusted=True,
        helper_epoch=42,
    )
    fault = PageFault(42, 1, session.surface_id, "new", "context_queue_full", 1, 1)
    harness.registry.faults.append(fault)
    harness.transactions._lifecycle._timer_tick()
    failed = harness.store.get_session(session.session_id)
    assert failed is not None and failed.status is WebSessionStatus.ERROR
    assert "context_queue_full" in failed.message
    assert harness.registry.acknowledged == []


def test_retained_ack_retry_does_not_repeat_window_cleanup(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    fault = PageFault(42, 1, session.surface_id, "document", "initialization_failed", 1, 1)
    harness.registry.faults.append(fault)
    harness.registry.retain_acknowledged_faults = True
    harness.transactions.prepare_visible_draw_ids(None)
    assert harness.registry.acknowledged == [fault]
    cleaned_requests = tuple(harness.pump.cleared)
    closed_surfaces = tuple(harness.registry.closed)
    assert harness.transactions._lifecycle._timer_tick() is not None
    assert harness.registry.acknowledged == [fault, fault]
    assert tuple(harness.pump.cleared) == cleaned_requests
    assert tuple(harness.registry.closed) == closed_surfaces
    harness.registry.faults.clear()
    assert harness.transactions._lifecycle._timer_tick() is None
    assert not harness.transactions._page_faults._cleaned


@pytest.mark.parametrize("epoch,surface_sequence,page_generation", [(41, 1, 3), (42, 2, 3), (42, 1, 1)])
def test_old_fault_cannot_end_a_new_page(
    tmp_path: Path, epoch: int, surface_sequence: int, page_generation: int
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.store.remember_page_generation(session.session_id, helper_epoch=42, page_generation=2)
    harness.store.activate_context(
        session.session_id,
        document_id="new",
        context_token="new-token",
        url="file:///index.html",
        trusted=True,
        helper_epoch=42,
    )
    fault = PageFault(epoch, 1, session.surface_id, "old", "communication_failed", surface_sequence, page_generation)
    harness.registry.faults.append(fault)
    harness.transactions._lifecycle._timer_tick()
    current = harness.store.get_session(session.session_id)
    assert current is not None and current.status is not WebSessionStatus.ERROR
    assert current.document_id == "new"
    assert not harness.pump.cleared
    assert harness.registry.acknowledged == [fault]


class _TransactionGeometryPort:
    def __init__(self, harness: _LifecycleHarness, web_root: Path) -> None:
        self.harness = harness
        self.web_root = web_root

    def update_visible_session_geometry(
        self,
        session_id: str,
        *,
        rect: WebWindowRect,
        css_viewport_size: WebViewportSize,
        pixel_size: WebBackingPixelSize,
        scale_factor: float,
    ) -> WebSessionInfo:
        return self.harness.transactions.update_visible_session_geometry(
            session_id,
            WebSessionGeometry(rect, css_viewport_size, pixel_size, scale_factor),
            web_root=self.web_root,
        )


@pytest.mark.parametrize("rebuilding", [False, True], ids=["queued", "rebuilding"])
@pytest.mark.parametrize("release_first", [False, True], ids=["scale-while-waiting", "scale-after-waiting"])
def test_display_scale_preserves_pending_surface_geometry(
    tmp_path: Path, rebuilding: bool, release_first: bool
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, store=WebSessionStore(max_slots=1))
    blocker = None
    if not rebuilding:
        blocker = harness.transactions.create_visible_session(
            replace(harness.request, window_key="blocker"), web_root=tmp_path
        )
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    if rebuilding:
        harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")
    else:
        assert session.slot.slot_id is None
    assert not harness.visible_state.contains(session.session_id)
    window_registry = WebWindowRegistry()
    window_registry.register(harness.record)
    window_registry.bind_session(
        plugin_id=harness.record.plugin_id,
        window_key=harness.record.window_key,
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    if release_first:
        if blocker is not None:
            harness.transactions.close_session(blocker.session_id)
        harness.transactions.prepare_visible_draw_ids(None)
    pending: dict[str, _PendingDisplayScale] = {}
    port = _TransactionGeometryPort(harness, tmp_path)
    for now, scale, expected_updates in [(1.0, 1.5, 0), (1.5, 1.5, 1), (2.0, 2.0, 0), (2.5, 2.0, 1)]:

        def scale_for_window(_pointer: int | None, target: float = scale) -> float:
            return target

        assert (
            sync_auto_display_scale_windows(
                registry=window_registry,
                scale_for_window=scale_for_window,
                geometry_port=port,
                pending=pending,
                now_monotonic=now,
            )
            == expected_updates
        )
    if not release_first:
        assert harness.registry.helper_port.resize_calls == []
        assert len(harness.registry.launches) == 1
        if blocker is not None:
            harness.transactions.close_session(blocker.session_id)
        harness.transactions.prepare_visible_draw_ids(None)
    harness.transactions.prepare_visible_draw_ids(None)
    assert len(harness.registry.launches) == 2
    updated = harness.store.get_session(session.session_id)
    assert updated is not None
    assert updated.status is WebSessionStatus.WAITING_FIRST_FRAME
    assert updated.scale_factor == 2.0
    assert updated.pixel_size == expected_web_window_pixel_size(updated.css_viewport_size, 2.0)
    assert window_registry.list_records()[0].rect == updated.rect
    launches = [surface for info, surface in harness.registry.launches if info.session_id == session.session_id]
    assert len(launches) == (2 if rebuilding else 1)
    surface = harness.registry.helper_port.resize_calls[-1][1] if release_first else launches[-1]
    assert surface.scale_factor == 2.0
    assert (surface.width, surface.height) == (updated.css_viewport_size.width, updated.css_viewport_size.height)


@pytest.mark.parametrize("rebuilding", [False, True], ids=["queued", "rebuilding"])
@pytest.mark.parametrize("failed", [False, True], ids=["closed", "failed"])
def test_geometry_does_not_revive_cancelled_surface(tmp_path: Path, rebuilding: bool, failed: bool) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path, store=WebSessionStore(max_slots=1))
    blocker = None
    if not rebuilding:
        blocker = harness.transactions.create_visible_session(
            replace(harness.request, window_key="blocker"), web_root=tmp_path
        )
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    if rebuilding:
        harness.transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="watchdog")
    if failed:
        harness.transactions.mark_visible_session_error(
            session.session_id, code=WebSessionErrorCode.HELPER_UNAVAILABLE, message="helper unavailable"
        )
    else:
        harness.transactions.close_session(session.session_id)
    pixel = expected_web_window_pixel_size(session.css_viewport_size, 2.0)
    geometry = WebSessionGeometry(
        WebWindowRect(x=session.rect.x, y=session.rect.y, width=pixel.width, height=pixel.height),
        session.css_viewport_size,
        pixel,
        2.0,
    )
    updated = harness.transactions.update_visible_session_geometry(session.session_id, geometry, web_root=tmp_path)
    assert updated.status in {WebSessionStatus.CLOSED, WebSessionStatus.ERROR}
    if blocker is not None:
        harness.transactions.close_session(blocker.session_id)
    harness.transactions.prepare_visible_draw_ids(None)
    harness.transactions.prepare_visible_draw_ids(None)
    assert len(harness.registry.launches) == 1
    assert harness.transactions.visible_session_ids() == ()


def test_viewport_resize_preserves_focus_and_rejects_old_layout(tmp_path: Path) -> None:
    from nexus_web.contracts.interaction import (
        WebDocumentMetrics,
        WebDragSnapshot,
        WebHitSnapshot,
        WebTextFocusSnapshot,
    )
    from nexus_web.runtime.geometry import WebSessionGeometry, expected_web_window_pixel_size

    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.prepare_visible_draw_ids(None)
    focus = WebTextFocusSnapshot(1, True, True, "input")
    popup = WebWindowRect(5, 10, 20, 30)
    harness.store.update_text_focus(session.session_id, text_focus=focus)
    harness.store.update_popup_rect(session.session_id, popup_rect=popup)
    old_view = session.css_viewport_size
    new_view = WebViewportSize(old_view.width - 1, old_view.height - 1)
    pixel = expected_web_window_pixel_size(new_view, session.scale_factor)
    geometry = WebSessionGeometry(WebWindowRect(0, 0, pixel.width, pixel.height), new_view, pixel, session.scale_factor)
    harness.transactions.update_visible_session_geometry(session.session_id, geometry, web_root=tmp_path)
    assert not harness.store.update_interaction_snapshot(
        session.session_id,
        document_metrics=WebDocumentMetrics(old_view.width, old_view.height, 1.0, 1),
        hit_snapshot=WebHitSnapshot(1, old_view, ()),
        drag_snapshot=WebDragSnapshot(1, old_view, (), ()),
    )
    current = harness.store.get_session(session.session_id)
    assert current is not None and current.text_focus == focus and current.popup_rect == popup
    assert current.hit_snapshot is None and current.drag_snapshot is None
    harness.store.activate_context(
        session.session_id,
        document_id="current",
        context_token="token",
        url=session.source.value,
        trusted=True,
        helper_epoch=1,
    )
    harness.store.mark_first_frame_ready(session.session_id, "drawn")
    harness.store.send_pending_layout_request(session.session_id, lambda generation: generation == 1)
    assert harness.store.update_interaction_snapshot(
        session.session_id,
        layout_generation=1,
        document_metrics=WebDocumentMetrics(new_view.width, new_view.height, 1.0, 2),
        hit_snapshot=WebHitSnapshot(2, new_view, ()),
        drag_snapshot=WebDragSnapshot(2, new_view, (), ()),
    )
    current = harness.store.get_session(session.session_id)
    assert current is not None and current.hit_snapshot is not None and current.hit_snapshot.surface_size == new_view
    assert current.surface_id == session.surface_id and current.session_id == session.session_id
    assert harness.registry.closed == []


def test_resize_watchdog_requires_frame_progress_and_bounds_stable_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web.runtime.geometry import WebSessionGeometry, expected_web_window_pixel_size
    from nexus_web.runtime.session.state import transitions

    now = [1.0]
    monkeypatch.setattr(transitions.time, "monotonic", lambda: now[0])
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _LifecycleHarness(tmp_path)
    session = harness.transactions.create_visible_session(harness.request, web_root=tmp_path)
    harness.transactions.prepare_visible_draw_ids(None)
    harness.store.activate_context(
        session.session_id,
        document_id="doc",
        context_token="token",
        url=session.source.value,
        trusted=True,
        helper_epoch=42,
    )
    harness.store.mark_first_frame_ready(session.session_id, "initial frame")
    waiting: float | None = None
    for tick in range(2, 22):
        now[0] = float(tick)
        view = WebViewportSize(100 + tick, 80)
        pixel = expected_web_window_pixel_size(view, session.scale_factor)
        geometry = WebSessionGeometry(WebWindowRect(0, 0, pixel.width, pixel.height), view, pixel, session.scale_factor)
        harness.transactions.update_visible_session_geometry(session.session_id, geometry, web_root=tmp_path)
        if tick == 2:
            waiting = harness.transactions.first_frame_wait_started(session.session_id)
        else:
            assert harness.transactions.first_frame_wait_started(session.session_id) == waiting
        harness.store.record_geometry_frame_progress(session.session_id)
        waiting = harness.transactions.first_frame_wait_started(session.session_id)
        assert waiting == now[0]
    now[0] = 100.0
    harness.store.record_geometry_frame_progress(session.session_id)
    assert harness.transactions.first_frame_wait_started(session.session_id) == 21.0
