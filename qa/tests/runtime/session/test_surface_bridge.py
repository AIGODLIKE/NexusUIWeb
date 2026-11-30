from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web import web
from nexus_web.contracts.availability import (
    WebRuntimePackageInfo,
    WebRuntimePackageStatus,
)
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.native_surface import WebFrameChannelConfig
from nexus_web.contracts.session import (
    WebFrameDrawResult,
    WebSessionInfo,
    WebSessionRequest,
    WebSessionStatus,
    WebSlotInfo,
    WebSlotStatus,
)
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import (
    clear_web_window_records,
    plan_web_window_session,
    reset_web_host_pointer_state,
)
from nexus_web.native.abi import NativeTeardownStatus
from nexus_web.native.platforms import NativeBridgePlatform
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.helper.page_faults import PageFault
from nexus_web.runtime.helper.ports import HelperLeasePort, HelperSessionRegistryPort
from nexus_web.runtime.helper.registry import HelperSessionCloseResult
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.surface import native_bridge as surface_bridge_module
from nexus_web.runtime.session.surface.lifecycle import PhysicalSurfaceGeneration, PhysicalSurfaceState
from nexus_web.runtime.session.surface.native_bridge import NativeSessionBridge, SurfaceBridgeCoordinator
from nexus_web.runtime.session.visible.startup import SessionStartupCoordinator
from nexus_web.runtime.session.visible.state import VisibleSessionState
from nexus_web.runtime.session.visible.surface_transactions import VisibleSurfaceTransactions
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.source.resource_resolver import clear_web_resource_roots
from qa.tests.runtime._runtime_fixtures import _draw_result
from qa.tests.runtime._runtime_test_state import reset_lifecycle_state


@pytest.fixture(autouse=True)
def clear_surface_bridge_test_state() -> None:
    reset_lifecycle_state()
    clear_web_window_records()
    reset_web_host_pointer_state()
    clear_web_resource_roots()


class _FakeNativeBridge:
    def __init__(self) -> None:
        self.draw_slots: list[int] = []

    def draw_slot(
        self,
        *,
        slot_id: int,
        x: int,
        y: int,
        width: int,
        height: int,
    ) -> WebFrameDrawResult:
        del x, y, width, height
        self.draw_slots.append(slot_id)
        result: WebFrameDrawResult = _draw_result()
        return result


class _FakeTeardownBridge:
    def __init__(
        self,
        *,
        stop_statuses: list[NativeTeardownStatus],
        shutdown_statuses: list[NativeTeardownStatus],
    ) -> None:
        self.stop_statuses = stop_statuses
        self.shutdown_statuses = shutdown_statuses
        self.stop_calls: list[int] = []

    def stop_slot(self, *, slot_id: int) -> NativeTeardownStatus:
        self.stop_calls.append(slot_id)
        return self.stop_statuses.pop(0)

    def shutdown(self) -> NativeTeardownStatus:
        return self.shutdown_statuses.pop(0)


class _FakeSessionStore:
    def __init__(self, sessions: tuple[WebSessionInfo, ...]) -> None:
        self.sessions = sessions
        self.ready_sessions: list[str] = []

    def list_sessions(self) -> tuple[WebSessionInfo, ...]:
        return self.sessions

    def get_session(self, session_id: str) -> WebSessionInfo | None:
        return {session.session_id: session for session in self.sessions}.get(session_id)

    def mark_first_frame_ready(self, session_id: str, message: str) -> WebSessionInfo | None:
        del message
        self.ready_sessions.append(session_id)
        for session in self.sessions:
            if session.session_id == session_id:
                return session
        raise WebSessionError(WebSessionErrorCode.TARGET_SESSION_NOT_FOUND, "session missing")


class _FakeRebuildRegistry:
    def read_page_faults(self) -> tuple[PageFault, ...]:
        return ()

    def __init__(self) -> None:
        self.closed: list[str] = []

    def helper_for_session(self, session_id: str) -> None:
        del session_id
        return None

    def close_session(self, session_id: str, *, surface_id: str) -> HelperSessionCloseResult:
        del surface_id
        self.closed.append(session_id)
        return HelperSessionCloseResult(close_status="complete")

    def poll_session_close(self, session_id: str) -> str:
        del session_id
        return "complete"

    def sync(self) -> tuple[object, ...]:
        return ()


class _FakeWebUIPump:
    def clear_session(
        self, session: WebSessionInfo, helper: object, *, reason: str, emit_lifecycle: bool = True
    ) -> None:
        del session, helper, reason


class _FakeDeferredRebuildBridge:
    def __init__(self) -> None:
        self.teardown_scheduler = None
        self.stop_calls: list[int] = []
        self.status_calls: list[int] = []
        self._statuses = [NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE]

    def stop_slot(self, *, slot_id: int) -> NativeTeardownStatus:
        self.stop_calls.append(slot_id)
        return NativeTeardownStatus.PENDING

    def slot_teardown_status(self, *, slot_id: int) -> NativeTeardownStatus:
        self.status_calls.append(slot_id)
        return self._statuses.pop(0)


def _unexpected_bridge_load(_web_root: Path, _layout: NativeBridgePlatform) -> NativeSessionBridge:
    raise AssertionError("test did not expect a native bridge load")


def _bridge_symbols_match(
    _bridge: NativeSessionBridge,
    _web_root: Path,
    _layout: NativeBridgePlatform,
) -> bool:
    return True


def _session_from_request(
    request: WebSessionRequest,
    *,
    session_id: str = "session-main",
    status: WebSessionStatus = WebSessionStatus.WAITING_FIRST_FRAME,
) -> WebSessionInfo:
    return WebSessionInfo(
        session_id=session_id,
        plugin_id=request.plugin_id,
        client_key=request.client_key,
        helper_key="shared-helper",
        browser_state_key=request.browser_state_key or "plugin/plugin.host",
        surface_id=f"surface-{session_id}",
        source=request.source,
        status=status,
        slot=WebSlotInfo(
            slot_id=7,
            status=WebSlotStatus.RUNNING,
            message="slot running",
        ),
        rect=request.rect,
        css_viewport_size=request.css_viewport_size,
        pixel_size=request.pixel_size,
        scale_factor=request.scale_factor,
        browser_id=None,
        document_id=f"document-{session_id}",
        current_url=request.source.value,
        title=None,
        can_go_back=False,
        can_go_forward=False,
        loading=True,
        hidden=False,
        debug_name=request.debug_name,
        created_at_monotonic=1.0,
        updated_at_monotonic=1.0,
        error_code=None,
        message="waiting for first frame",
        window_key=request.window_key,
        interaction=request.interaction,
    )


def test_surface_bridge_draw_visible_sessions_preserves_requested_order(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    first_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="first-ordered",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    second_plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="second-ordered",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    first_session = replace(
        _session_from_request(first_plan.session_request, session_id="session-first-ordered"),
        slot=WebSlotInfo(slot_id=1, status=WebSlotStatus.RUNNING, message="slot running"),
        status=WebSessionStatus.RUNNING,
    )
    second_session = replace(
        _session_from_request(second_plan.session_request, session_id="session-second-ordered"),
        slot=WebSlotInfo(slot_id=2, status=WebSlotStatus.RUNNING, message="slot running"),
        status=WebSessionStatus.RUNNING,
    )
    platform = NativeBridgePlatform(
        platform_name="test",
        arch="test",
        bridge_abi=2,
        bridge_filename="bridge",
    )
    fake_bridge = _FakeNativeBridge()
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=_unexpected_bridge_load,
        bridge_symbol_matcher=_bridge_symbols_match,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, fake_bridge)
    monkeypatch.setattr(surface_bridge_module, "current_native_bridge_platform", lambda: platform)

    draw_results = coordinator.draw_visible_session_results(
        store=cast(WebSessionStore, _FakeSessionStore((first_session, second_session))),
        session_ids=("session-second-ordered", "session-first-ordered"),
        web_root=tmp_path,
    )

    assert tuple(item.session_id for item in draw_results) == ("session-second-ordered", "session-first-ordered")
    assert fake_bridge.draw_slots == [2, 1]


def test_surface_bridge_retains_pending_native_owner_until_reaped(tmp_path: Path) -> None:
    fake_bridge = _FakeTeardownBridge(
        stop_statuses=[NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE],
        shutdown_statuses=[NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE],
    )
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=_unexpected_bridge_load,
        bridge_symbol_matcher=_bridge_symbols_match,
    )
    native_bridge = cast(NativeSessionBridge, fake_bridge)
    coordinator._surface_bridge = native_bridge

    coordinator.stop_slot(slot_id=3)

    assert coordinator._surface_bridge is native_bridge
    assert coordinator._pending_stop_slots == {3}
    coordinator.draw_visible_session_results(
        store=cast(WebSessionStore, _FakeSessionStore(())),
        session_ids=(),
        web_root=tmp_path,
    )
    assert coordinator._pending_stop_slots == set()
    assert coordinator.shutdown_bridge() is NativeTeardownStatus.PENDING
    assert coordinator._surface_bridge is native_bridge
    assert coordinator.shutdown_bridge() is NativeTeardownStatus.COMPLETE
    assert coordinator._surface_bridge is None


def test_surface_bridge_waits_for_lifecycle_owner_to_poll_pending_slot() -> None:
    callbacks: list[Callable[[], float | None]] = []
    fake_bridge = _FakeTeardownBridge(
        stop_statuses=[NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE],
        shutdown_statuses=[],
    )
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=_unexpected_bridge_load,
        bridge_symbol_matcher=_bridge_symbols_match,
        teardown_scheduler=callbacks.append,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, fake_bridge)

    assert coordinator.stop_slot(slot_id=5) is NativeTeardownStatus.PENDING
    assert callbacks == []
    assert coordinator.slot_teardown_status(slot_id=5) is NativeTeardownStatus.COMPLETE
    assert fake_bridge.stop_calls == [5, 5]


def test_surface_bridge_waits_for_lifecycle_owner_to_poll_pending_shutdown() -> None:
    callbacks: list[Callable[[], float | None]] = []
    fake_bridge = _FakeTeardownBridge(
        stop_statuses=[],
        shutdown_statuses=[NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE],
    )
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=_unexpected_bridge_load,
        bridge_symbol_matcher=_bridge_symbols_match,
        teardown_scheduler=callbacks.append,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, fake_bridge)

    assert coordinator.shutdown_bridge() is NativeTeardownStatus.PENDING
    assert callbacks == []
    assert coordinator.shutdown_bridge() is NativeTeardownStatus.COMPLETE
    assert coordinator._surface_bridge is None


@pytest.mark.parametrize(
    "shutdown_statuses",
    [
        [NativeTeardownStatus.PENDING, NativeTeardownStatus.PENDING],
        [NativeTeardownStatus.TERMINAL],
    ],
)
def test_surface_bridge_blocks_slot_start_during_incomplete_shutdown(
    shutdown_statuses: list[NativeTeardownStatus],
    tmp_path: Path,
) -> None:
    expected_status = shutdown_statuses[0]
    fake_bridge = _FakeTeardownBridge(
        stop_statuses=[],
        shutdown_statuses=list(shutdown_statuses),
    )
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=_unexpected_bridge_load,
        bridge_symbol_matcher=_bridge_symbols_match,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, fake_bridge)
    layout = NativeBridgePlatform(
        platform_name="windows",
        arch="x64",
        bridge_abi=8,
        bridge_filename="bridge.dll",
    )
    frame_channel = WebFrameChannelConfig.windows_shared_memory(
        channel_id="frame-channel",
        runtime_id="runtime-test",
        helper_key="shared-helper",
        session_id="session-test",
        slot_index=0,
        auth_token="auth-token",
    )
    initial_status = coordinator.shutdown_bridge()

    blocked = coordinator.start_slot(
        web_root=tmp_path,
        layout=layout,
        slot_id=0,
        frame_channel=frame_channel,
    )

    assert initial_status is expected_status
    assert blocked.ok is False
    assert "shutdown" in blocked.message
    assert coordinator._surface_bridge is cast(NativeSessionBridge, fake_bridge)


def test_visible_surface_rebuild_waits_for_native_slot_teardown(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="deferred-rebuild",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    store = WebSessionStore()
    session = store.create_waiting_session(plan.session_request)
    visible_state = VisibleSessionState()
    visible_state.add(session.session_id)
    registry = _FakeRebuildRegistry()
    bridge = _FakeDeferredRebuildBridge()
    layout = NativeBridgePlatform(
        platform_name="windows",
        arch="x64",
        bridge_abi=8,
        bridge_filename="bridge.dll",
    )
    package = WebRuntimePackageInfo(
        status=WebRuntimePackageStatus.AVAILABLE,
        provider="test",
        package_path=str(tmp_path),
        helper_path=str(tmp_path),
        helper_executable=str(tmp_path / "helper.exe"),
        platform="windows",
        arch="x64",
        runtime_version="test",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=8,
        build_kind="runtime",
        data_root=str(tmp_path),
        message="available",
    )
    assembled: list[str] = []

    def assemble(
        self: VisibleSurfaceTransactions,
        current: WebSessionInfo,
        **_kwargs: object,
    ) -> WebSessionInfo:
        assembled.append(current.session_id)
        self.visible_state.add(current.session_id)
        return self.session_store.mark_surface_created(current.session_id, "surface rebuilt")

    def runtime_package(
        _root: Path,
        _layout: NativeBridgePlatform,
    ) -> SimpleNamespace:
        return SimpleNamespace(info=package, blocker_message="")

    monkeypatch.setattr(VisibleSurfaceTransactions, "_assemble_visible_surface", assemble)
    transactions = VisibleSurfaceTransactions(
        runtime_id="runtime-test",
        process_token=None,
        helper_lifecycle=cast(HelperLeasePort, object()),
        helper_registry=cast(HelperSessionRegistryPort, registry),
        session_store=store,
        surface_bridge=cast(SurfaceBridgeCoordinator, bridge),
        visible_state=visible_state,
        startup=cast(
            SessionStartupCoordinator,
            SimpleNamespace(
                current_platform=lambda: layout,
                check_runtime_package=runtime_package,
            ),
        ),
        webui_pump=cast(WebUIEventPump, _FakeWebUIPump()),
    )
    assert session.slot.slot_id is not None
    transactions._lifecycle._generations[session.session_id] = PhysicalSurfaceGeneration(
        session_id=session.session_id,
        slot_id=session.slot.slot_id,
        generation="generation-original",
        state=PhysicalSurfaceState.ACTIVE,
        started_monotonic=0.0,
        last_progress_monotonic=0.0,
    )

    rebuilding = transactions.rebuild_visible_surface(session, web_root=tmp_path, reason="token terminal")

    assert rebuilding.status is WebSessionStatus.WAITING_CREATE_ACK
    assert assembled == []
    assert transactions.prepare_visible_draw_ids(None) == ()
    assert assembled == []
    assert transactions.prepare_visible_draw_ids(None) == ()
    assert assembled == []
    assert transactions.prepare_visible_draw_ids(None) == (session.session_id,)
    assert assembled == [session.session_id]
    assert bridge.stop_calls == [session.slot.slot_id]
    assert bridge.status_calls == [session.slot.slot_id, session.slot.slot_id]


def test_surface_bridge_does_not_poll_terminal_slot_again() -> None:
    fake_bridge = _FakeTeardownBridge(
        stop_statuses=[NativeTeardownStatus.TERMINAL],
        shutdown_statuses=[],
    )
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=_unexpected_bridge_load,
        bridge_symbol_matcher=_bridge_symbols_match,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, fake_bridge)

    coordinator.stop_slot(slot_id=4)

    assert fake_bridge.stop_calls == [4]
    assert coordinator._pending_stop_slots == set()
    assert coordinator._terminal_stop_slots == {4}
    assert coordinator.unavailable_slot_ids() == frozenset({4})
    assert coordinator.slot_teardown_status(slot_id=4) is NativeTeardownStatus.TERMINAL


def test_surface_bridge_reports_pending_slot_without_advancing_gpu_teardown() -> None:
    fake_bridge = _FakeTeardownBridge(
        stop_statuses=[NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE],
        shutdown_statuses=[],
    )
    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=_unexpected_bridge_load,
        bridge_symbol_matcher=_bridge_symbols_match,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, fake_bridge)

    assert coordinator.stop_slot(slot_id=6) is NativeTeardownStatus.PENDING

    assert coordinator.unavailable_slot_ids() == frozenset({6})
    assert coordinator.prepare_for_slot_start() is NativeTeardownStatus.COMPLETE
    assert fake_bridge.stop_calls == [6]
    assert coordinator.slot_teardown_status(slot_id=6) is NativeTeardownStatus.COMPLETE
    assert coordinator.unavailable_slot_ids() == frozenset()
    assert fake_bridge.stop_calls == [6, 6]


def test_surface_bridge_never_reuses_stale_bridge_while_teardown_is_pending(
    tmp_path: Path,
) -> None:
    stale_bridge = _FakeTeardownBridge(
        stop_statuses=[],
        shutdown_statuses=[NativeTeardownStatus.PENDING, NativeTeardownStatus.COMPLETE],
    )
    replacement_bridge = _FakeNativeBridge()

    def reject_cached_bridge(
        _bridge: NativeSessionBridge,
        _web_root: Path,
        _layout: NativeBridgePlatform,
    ) -> bool:
        return False

    def load_replacement(
        _web_root: Path,
        _layout: NativeBridgePlatform,
    ) -> NativeSessionBridge:
        return cast(NativeSessionBridge, replacement_bridge)

    coordinator = SurfaceBridgeCoordinator(
        runtime_id="runtime-test",
        bridge_loader=load_replacement,
        bridge_symbol_matcher=reject_cached_bridge,
    )
    coordinator._surface_bridge = cast(NativeSessionBridge, stale_bridge)
    layout = NativeBridgePlatform(
        platform_name="windows",
        arch="x64",
        bridge_abi=8,
        bridge_filename="bridge.dll",
    )
    frame_channel = WebFrameChannelConfig.windows_shared_memory(
        channel_id="frame-channel",
        runtime_id="runtime-test",
        helper_key="shared-helper",
        session_id="session-test",
        slot_index=0,
        auth_token="auth-token",
    )

    blocked = coordinator.start_slot(
        web_root=tmp_path,
        layout=layout,
        slot_id=0,
        frame_channel=frame_channel,
    )

    assert blocked.ok is False
    assert "incomplete GPU teardown" in blocked.message
    assert coordinator._surface_bridge is cast(NativeSessionBridge, stale_bridge)
    assert coordinator._bridge_for(tmp_path, layout, validate_symbols=True) is cast(
        NativeSessionBridge, replacement_bridge
    )
    assert coordinator._surface_bridge is cast(NativeSessionBridge, replacement_bridge)
