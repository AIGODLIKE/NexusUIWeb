from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from nexus_web import web
from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebRuntimePackageInfo,
)
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus, WebSlotStatus
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import plan_web_window_session
from nexus_web.native.abi import NativeTeardownStatus
from nexus_web.native.platforms import NativeBridgePlatform
from nexus_web.runtime.helper.page_faults import PageFault
from nexus_web.runtime.helper.ports import HelperSessionRegistryPort
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.surface.lifecycle import (
    PhysicalSurfaceGeneration,
    PhysicalSurfaceState,
    VisibleSurfaceLifecycle,
)
from nexus_web.runtime.session.surface.native_bridge import SurfaceBridgeCoordinator
from qa.tests.runtime._runtime_fixtures import _available_runtime_package

_LAYOUT = NativeBridgePlatform(
    platform_name="test",
    arch="test",
    bridge_abi=8,
    bridge_filename="bridge",
)
_WINDOWS_LAYOUT = NativeBridgePlatform(
    platform_name="windows",
    arch="x64",
    bridge_abi=8,
    bridge_filename="bridge.dll",
)
_MACOS_LAYOUT = NativeBridgePlatform(
    platform_name="macos",
    arch="arm64",
    bridge_abi=8,
    bridge_filename="bridge.dylib",
)


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class _Registry:
    def __init__(self) -> None:
        self.close_statuses: dict[str, str] = {}
        self.idle_stops = 0
        self.faults: list[PageFault] = []
        self.acknowledged: list[PageFault] = []

    def poll_session_close(self, session_id: str) -> str:
        return self.close_statuses.get(session_id, "complete")

    def stop_idle_helpers(self) -> tuple[WebHelperProcessInfo, ...]:
        self.idle_stops += 1
        return ()

    def begin_stop_idle_helpers(self) -> int:
        self.idle_stops += 1
        return 0

    def poll_stopping_helpers(self) -> int:
        return 0

    def read_page_faults(self) -> tuple[PageFault, ...]:
        return tuple(self.faults)

    def acknowledge_page_fault(self, fault: PageFault) -> None:
        self.acknowledged.append(fault)
        self.faults.remove(fault)

    def has_stopping_helpers(self) -> bool:
        return False


class _Bridge:
    def __init__(self) -> None:
        self.stop_results: list[NativeTeardownStatus] = []
        self.poll_results: list[NativeTeardownStatus] = []
        self.shutdown_results: list[NativeTeardownStatus] = []
        self.stop_calls: list[int] = []
        self.shutdown_calls = 0
        self.shutdown_status = NativeTeardownStatus.COMPLETE

    def prepare_for_slot_start(self) -> NativeTeardownStatus:
        return self.shutdown_status

    def unavailable_slot_ids(self) -> frozenset[int]:
        return frozenset()

    def stop_slot(self, *, slot_id: int) -> NativeTeardownStatus:
        self.stop_calls.append(slot_id)
        return self.stop_results.pop(0) if self.stop_results else NativeTeardownStatus.COMPLETE

    def slot_teardown_status(self, *, slot_id: int) -> NativeTeardownStatus:
        del slot_id
        return self.poll_results.pop(0) if self.poll_results else NativeTeardownStatus.COMPLETE

    def shutdown_bridge(self) -> NativeTeardownStatus:
        self.shutdown_calls += 1
        self.shutdown_status = self.shutdown_results.pop(0) if self.shutdown_results else NativeTeardownStatus.COMPLETE
        return self.shutdown_status


class _Harness:
    def __init__(
        self,
        tmp_path: Path,
        *,
        max_slots: int = 1,
        max_terminal_sessions: int = 12,
        layout: NativeBridgePlatform = _LAYOUT,
    ) -> None:
        self.tmp_path = tmp_path
        self.clock = _Clock()
        self.store = WebSessionStore(
            max_slots=max_slots,
            max_terminal_sessions=max_terminal_sessions,
        )
        self.registry = _Registry()
        self.bridge = _Bridge()
        self.layout = layout
        self.assembled: list[str] = []
        self.finished: list[str] = []
        self.lifecycle = VisibleSurfaceLifecycle(
            session_store=self.store,
            helper_registry=cast(HelperSessionRegistryPort, self.registry),
            surface_bridge=cast(SurfaceBridgeCoordinator, self.bridge),
            assemble=self._assemble,
            clock=self.clock,
            on_generation_finished=self.finished.append,
        )

    def request(self, window_key: str) -> WebSessionRequest:
        plan = plan_web_window_session(
            plugin_id="plugin.host",
            client_key=f"client.{window_key}",
            window_key=window_key,
            spec=WebWindowSpec(
                app=web.local_app("index.html"),
                size=web.window_size((100, 80)),
            ),
            default_root=self.tmp_path,
        )
        return plan.session_request

    def enqueue(self, window_key: str) -> WebSessionInfo:
        session = self.store.create_slot_pending_session(self.request(window_key))
        return self.lifecycle.enqueue(
            session,
            generation=f"generation-{window_key}",
            web_root=self.tmp_path,
            layout=self.layout,
            runtime_package=_available_runtime_package(self.tmp_path),
            create_requested_message="create requested",
        )

    def _assemble(
        self,
        session: WebSessionInfo,
        *,
        slot_id: int,
        web_root: Path,
        layout: NativeBridgePlatform,
        runtime_package: WebRuntimePackageInfo,
        create_requested_message: str,
        reset_diagnostics_on_success: bool = False,
    ) -> WebSessionInfo:
        del slot_id, web_root, layout, runtime_package, reset_diagnostics_on_success
        self.assembled.append(session.session_id)
        self.store.mark_surface_create_requested(session.session_id, create_requested_message)
        return self.store.mark_surface_created(session.session_id, "surface created")


def _generation(state: PhysicalSurfaceState) -> PhysicalSurfaceGeneration:
    return PhysicalSurfaceGeneration(
        session_id="session",
        slot_id=0,
        generation="generation",
        state=state,
        started_monotonic=0.0,
        last_progress_monotonic=0.0,
    )


@pytest.mark.parametrize(
    ("source", "target"),
    (
        (PhysicalSurfaceState.FREE, PhysicalSurfaceState.PREPARING),
        (PhysicalSurfaceState.PREPARING, PhysicalSurfaceState.ACTIVE),
        (PhysicalSurfaceState.PREPARING, PhysicalSurfaceState.DRAINING),
        (PhysicalSurfaceState.ACTIVE, PhysicalSurfaceState.DRAINING),
        (PhysicalSurfaceState.DRAINING, PhysicalSurfaceState.FREE),
        (PhysicalSurfaceState.DRAINING, PhysicalSurfaceState.QUARANTINED),
    ),
)
def test_every_declared_physical_transition_is_legal(
    source: PhysicalSurfaceState,
    target: PhysicalSurfaceState,
) -> None:
    generation = _generation(source)

    VisibleSurfaceLifecycle._transition(generation, target)

    assert generation.state is target


@pytest.mark.parametrize(
    ("source", "target"),
    tuple(
        (source, target)
        for source in PhysicalSurfaceState
        for target in PhysicalSurfaceState
        if source is not target
        and (source, target)
        not in {
            (PhysicalSurfaceState.FREE, PhysicalSurfaceState.PREPARING),
            (PhysicalSurfaceState.PREPARING, PhysicalSurfaceState.ACTIVE),
            (PhysicalSurfaceState.PREPARING, PhysicalSurfaceState.DRAINING),
            (PhysicalSurfaceState.ACTIVE, PhysicalSurfaceState.DRAINING),
            (PhysicalSurfaceState.DRAINING, PhysicalSurfaceState.FREE),
            (PhysicalSurfaceState.DRAINING, PhysicalSurfaceState.QUARANTINED),
        }
    ),
)
def test_undeclared_direct_physical_transitions_are_rejected(
    source: PhysicalSurfaceState,
    target: PhysicalSurfaceState,
) -> None:
    with pytest.raises(RuntimeError, match="Illegal physical surface transition"):
        VisibleSurfaceLifecycle._transition(_generation(source), target)


def test_logical_close_retains_slot_until_both_close_facts_complete(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path)
    first = harness.enqueue("first")
    harness.registry.close_statuses[first.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.COMPLETE]

    closed = harness.lifecycle.retire(first.session_id, helper_close_status="pending")
    second = harness.enqueue("second")

    assert closed.status is WebSessionStatus.CLOSED
    assert harness.store.summary().occupied_slots == 1
    assert second.status is WebSessionStatus.STARTING_SLOT
    assert harness.assembled == [first.session_id]
    assert harness.bridge.stop_calls == []

    harness.registry.close_statuses[first.session_id] = "complete"
    harness.lifecycle.advance(valid_gpu_context=True)

    promoted = harness.store.get_session(second.session_id)
    assert promoted is not None
    assert promoted.status is WebSessionStatus.WAITING_FIRST_FRAME
    assert promoted.slot.slot_id == first.slot.slot_id
    assert harness.assembled == [first.session_id, second.session_id]


def test_fifo_preserves_window_order_and_updates_latest_intent_in_place(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path)
    active = harness.enqueue("active")
    harness.registry.close_statuses[active.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.COMPLETE]
    harness.lifecycle.retire(active.session_id, helper_close_status="pending")
    first_waiter = harness.enqueue("first-waiter")
    second_waiter = harness.enqueue("second-waiter")
    updated_request = replace(harness.request("first-waiter"), cef_target_fps=30)

    updated = harness.lifecycle.update_pending(
        first_waiter.session_id,
        updated_request,
        generation="generation-first-waiter-latest",
        web_root=tmp_path,
        layout=_LAYOUT,
        runtime_package=_available_runtime_package(tmp_path),
        create_requested_message="latest create requested",
    )

    assert updated.cef_target_fps == 30
    assert harness.lifecycle.owned_session_ids() == (
        first_waiter.session_id,
        second_waiter.session_id,
        active.session_id,
    )

    harness.registry.close_statuses[active.session_id] = "complete"
    harness.lifecycle.advance(valid_gpu_context=True)

    assert harness.assembled[-1] == first_waiter.session_id
    still_waiting = harness.store.get_session(second_waiter.session_id)
    assert still_waiting is not None
    assert still_waiting.status is WebSessionStatus.STARTING_SLOT


def test_watchdog_does_not_count_time_without_eligible_gpu_cleanup(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path)
    session = harness.enqueue("pending")
    harness.registry.close_statuses[session.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.PENDING]
    harness.lifecycle.retire(session.session_id, helper_close_status="pending")

    for now in (2.0, 4.0, 10.0, 100.0):
        harness.clock.now = now
        harness.bridge.poll_results.append(NativeTeardownStatus.PENDING)
        harness.lifecycle.advance(valid_gpu_context=False)

    generation = harness.lifecycle.snapshot()[0]
    assert generation.state is PhysicalSurfaceState.DRAINING
    assert generation.eligible_cleanup_attempts == 0
    assert harness.bridge.stop_calls == []


def test_watchdog_quarantines_after_rechecks_and_eligible_attempts(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path)
    session = harness.enqueue("stuck")
    harness.registry.close_statuses[session.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.PENDING]
    harness.lifecycle.retire(session.session_id, helper_close_status="pending")

    for now in (2.0, 3.0, 8.0):
        harness.clock.now = now
        harness.bridge.poll_results.append(NativeTeardownStatus.PENDING)
        harness.lifecycle.advance(valid_gpu_context=True)

    terminal = harness.store.get_session(session.session_id)
    diagnostic = harness.lifecycle.diagnostics()[-1]
    assert terminal is not None
    assert terminal.slot.status is WebSlotStatus.FAULTED
    assert terminal.error_code is WebSessionErrorCode.NATIVE_BRIDGE_NOT_READY
    assert "remaining_slots=0" in terminal.message
    assert diagnostic.final_state is PhysicalSurfaceState.QUARANTINED
    assert diagnostic.eligible_cleanup_attempts == 3


def test_terminal_history_does_not_prune_a_generation_before_physical_finish(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path, max_terminal_sessions=0)
    session = harness.enqueue("retained-until-drained")
    harness.registry.close_statuses[session.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.COMPLETE]

    harness.lifecycle.retire(session.session_id, helper_close_status="pending")

    assert harness.store.get_session(session.session_id) is not None
    assert harness.store.summary().occupied_slots == 1

    harness.registry.close_statuses[session.session_id] = "complete"
    harness.lifecycle.advance(valid_gpu_context=True)

    assert harness.store.get_session(session.session_id) is None
    assert harness.store.summary().occupied_slots == 0


def test_watchdog_deadline_starts_when_a_long_lived_generation_begins_draining(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path)
    session = harness.enqueue("long-lived")
    harness.clock.now = 100.0
    harness.registry.close_statuses[session.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.PENDING]
    harness.lifecycle.retire(session.session_id, helper_close_status="pending")

    for now in (102.0, 103.0, 107.0):
        harness.clock.now = now
        harness.bridge.poll_results.append(NativeTeardownStatus.PENDING)
        harness.lifecycle.advance(valid_gpu_context=True)

    assert harness.lifecycle.snapshot()[0].state is PhysicalSurfaceState.DRAINING

    harness.clock.now = 108.0
    harness.bridge.poll_results.append(NativeTeardownStatus.PENDING)
    harness.lifecycle.advance(valid_gpu_context=True)

    assert harness.lifecycle.snapshot() == ()
    assert harness.lifecycle.diagnostics()[-1].final_state is PhysicalSurfaceState.QUARANTINED


def test_watchdog_can_quarantine_helper_only_stall_without_gpu_context(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path)
    session = harness.enqueue("helper-stuck")
    harness.registry.close_statuses[session.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.COMPLETE]
    harness.lifecycle.retire(session.session_id, helper_close_status="pending")
    harness.lifecycle.advance(valid_gpu_context=True)

    for now in (2.0, 3.0, 8.0):
        harness.clock.now = now
        harness.lifecycle.advance(valid_gpu_context=False)

    terminal = harness.store.get_session(session.session_id)
    assert terminal is not None
    assert terminal.status is WebSessionStatus.CLOSED
    assert terminal.error_code is WebSessionErrorCode.HELPER_UNAVAILABLE
    assert harness.lifecycle.diagnostics()[-1].eligible_cleanup_attempts == 3


def test_windows_close_reopen_keeps_bridge_ready_and_defers_gpu_stop_to_draw(
    tmp_path: Path,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path, layout=_WINDOWS_LAYOUT)
    first = harness.enqueue("transparent")

    harness.lifecycle.retire(
        first.session_id,
        helper_close_status="complete",
        stop_idle_helper=True,
    )

    assert harness.lifecycle.needs_draw_context() is True
    harness.lifecycle.advance(valid_gpu_context=False)
    assert harness.bridge.stop_calls == []
    assert harness.bridge.shutdown_calls == 0

    harness.lifecycle.advance(valid_gpu_context=True)

    assert harness.bridge.stop_calls == [first.slot.slot_id]
    assert harness.bridge.shutdown_calls == 0
    assert harness.registry.idle_stops == 1
    reopened = harness.enqueue("transparent")
    assert reopened.status is WebSessionStatus.WAITING_FIRST_FRAME
    assert reopened.slot.slot_id == first.slot.slot_id
    assert harness.bridge.shutdown_calls == 0


def test_explicit_runtime_release_can_finish_without_a_draw_context(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path, layout=_WINDOWS_LAYOUT)
    session = harness.enqueue("teardown")
    harness.lifecycle.retire(session.session_id, helper_close_status="complete")

    status = harness.lifecycle.request_runtime_release(immediate=True)
    harness.lifecycle.advance(valid_gpu_context=False)

    assert status is NativeTeardownStatus.PENDING
    assert harness.bridge.stop_calls == [session.slot.slot_id]
    assert harness.bridge.shutdown_calls == 1
    assert harness.lifecycle.snapshot() == ()


def test_new_open_finishes_an_in_progress_macos_idle_shutdown(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path, layout=_MACOS_LAYOUT)
    first = harness.enqueue("first")
    harness.lifecycle.retire(first.session_id, helper_close_status="complete")
    harness.lifecycle.advance(valid_gpu_context=True)
    harness.bridge.shutdown_results = [
        NativeTeardownStatus.PENDING,
        NativeTeardownStatus.COMPLETE,
    ]
    harness.clock.now = 60.0
    harness.lifecycle.advance(valid_gpu_context=False)

    reopened = harness.enqueue("reopened")

    assert reopened.status is WebSessionStatus.STARTING_SLOT
    assert harness.bridge.shutdown_calls == 1
    harness.lifecycle.advance(valid_gpu_context=False)
    ready = harness.store.get_session(reopened.session_id)
    assert ready is not None
    assert ready.status is WebSessionStatus.WAITING_FIRST_FRAME
    assert harness.bridge.shutdown_calls == 2


def test_retiring_a_queued_intent_releases_its_generation_epoch(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    harness = _Harness(tmp_path)
    active = harness.enqueue("active")
    harness.registry.close_statuses[active.session_id] = "pending"
    harness.bridge.stop_results = [NativeTeardownStatus.PENDING]
    harness.lifecycle.retire(active.session_id, helper_close_status="pending")
    queued = harness.enqueue("queued")

    harness.lifecycle.retire(queued.session_id, helper_close_status="complete")

    assert harness.finished == [queued.session_id]
    closed = harness.store.get_session(queued.session_id)
    assert closed is not None
    assert closed.status is WebSessionStatus.CLOSED
