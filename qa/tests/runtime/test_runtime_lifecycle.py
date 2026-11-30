from __future__ import annotations

from dataclasses import FrozenInstanceError, replace
from typing import cast

import pytest

from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebHelperStatus,
)
from nexus_web.contracts.errors import WebSessionError, WebSessionErrorCode
from nexus_web.contracts.session import (
    WebSessionInfo,
    WebSessionRequest,
    WebSessionStatus,
    WebSlotStatus,
)
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.native.abi import NativeTeardownStatus
from nexus_web.runtime.helper.pool import WebHelperPool
from nexus_web.runtime.helper.registry import HelperRegistry
from nexus_web.runtime.manager import WebRuntime
from nexus_web.runtime.session.refresh_budget import RefreshBudget, get_process_refresh_budget
from nexus_web.runtime.session.state.slot_table import WebSlotTable
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.surface.native_bridge import SurfaceBridgeCoordinator
from nexus_web.runtime.session.visible.coordinator import VisibleSessionCoordinator
from nexus_web.runtime.window_target import WebWindowTarget, create_web_window_target


def _helper(status: WebHelperStatus, message: str) -> WebHelperProcessInfo:
    return WebHelperProcessInfo(
        status=status,
        pid=100 if status == WebHelperStatus.RUNNING else None,
        executable=None,
        working_dir=None,
        data_root=None,
        started_at_monotonic=1.0 if status == WebHelperStatus.RUNNING else None,
        last_exit_code=None,
        restart_count=0,
        message=message,
    )


def _request() -> WebSessionRequest:
    return WebSessionRequest(
        plugin_id="plugin.runtime",
        client_key="client.runtime",
        source=WebSourceInfo(
            kind=WebSourceKind.REMOTE_URL,
            value="https://example.test/",
        ),
        window_key="main",
    )


class _FakeHelperPool:
    def __init__(self) -> None:
        self.process_token = "process-token"
        self.last_reuse_reason = "test"
        self.stop_all_calls = 0

    def stop_all(self) -> WebHelperProcessInfo:
        self.stop_all_calls += 1
        return _helper(WebHelperStatus.STOPPED, "stopped")


class _FakeHelperRegistry:
    def __init__(self, status: WebHelperStatus = WebHelperStatus.RUNNING) -> None:
        self.stop_all_calls = 0
        self.status = status

    def helper_status(self) -> WebHelperProcessInfo:
        return _helper(self.status, "helper status")

    def stop_all(self) -> WebHelperProcessInfo:
        self.stop_all_calls += 1
        return _helper(WebHelperStatus.STOPPED, "registry stopped")


class _FakeSurfaceBridge:
    def __init__(self) -> None:
        self.shutdown_calls = 0
        self.reset_draw_diagnostics_calls = 0

    def shutdown_bridge(self) -> NativeTeardownStatus:
        self.shutdown_calls += 1
        return NativeTeardownStatus.COMPLETE

    def reset_draw_diagnostics(self, session_id: str | None = None) -> None:
        del session_id
        self.reset_draw_diagnostics_calls += 1


class _FakeVisibleSessions:
    def __init__(self, store: WebSessionStore, *, close_error: Exception | None = None) -> None:
        self.store = store
        self.closed_session_ids: list[str] = []
        self.stop_visible_slots_calls = 0
        self.release_requests: list[bool] = []
        self.sync_calls = 0
        self._close_error = close_error

    def close_session_for_file_switch(self, session_id: str) -> object:
        if self._close_error is not None:
            raise self._close_error
        self.closed_session_ids.append(session_id)
        return self.store.close(session_id)

    def stop_visible_slots(self) -> None:
        self.stop_visible_slots_calls += 1

    def request_runtime_release(self, *, immediate: bool) -> NativeTeardownStatus:
        self.release_requests.append(immediate)
        return NativeTeardownStatus.COMPLETE

    def sync_sessions_with_helper(self, helper: WebHelperProcessInfo) -> None:
        del helper
        self.sync_calls += 1


class _StrictRefreshBudget:
    def __init__(self, max_active: int) -> None:
        self.max_active = max_active
        self.active_session_ids: set[str] = set()
        self.release_calls: list[str] = []

    def acquire(self, session_id: str) -> None:
        if not session_id:
            raise ValueError("session_id must be non-empty")
        if session_id in self.active_session_ids:
            raise AssertionError(f"duplicate refresh budget acquire: {session_id}")
        if len(self.active_session_ids) >= self.max_active:
            raise WebSessionError(WebSessionErrorCode.REFRESH_BUDGET_EXCEEDED, "refresh budget full")
        self.active_session_ids.add(session_id)

    def release(self, session_id: str) -> bool:
        if session_id not in self.active_session_ids:
            raise AssertionError(f"release without active refresh budget lease: {session_id}")
        self.active_session_ids.remove(session_id)
        self.release_calls.append(session_id)
        return True

    def active_count(self) -> int:
        return len(self.active_session_ids)


def _runtime(
    *,
    store: WebSessionStore,
    pool: _FakeHelperPool,
    registry: _FakeHelperRegistry,
    bridge: _FakeSurfaceBridge,
    visible: _FakeVisibleSessions,
) -> WebRuntime:
    return WebRuntime(
        _runtime_id="runtime-test",
        _process_id=1,
        _created_at_monotonic=1.0,
        _helper_pool=cast(WebHelperPool, pool),
        _helper_registry=cast(HelperRegistry, registry),
        _session_store=store,
        _surface_bridge=cast(SurfaceBridgeCoordinator, bridge),
        _visible_sessions=cast(VisibleSessionCoordinator, visible),
    )


@pytest.mark.parametrize("failure", ["session", "helper"])
def test_session_error_releases_refresh_budget_and_document_identity(failure: str) -> None:
    budget = RefreshBudget(max_active=1)
    store = WebSessionStore(max_slots=1, refresh_budget=budget)
    request = replace(
        _request(), source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="nexus-web://plugin/index.html")
    )
    first = store.create_waiting_session(request)

    def activate() -> WebSessionInfo:
        return store.activate_context(
            first.session_id,
            document_id="document",
            context_token="token",
            url=request.source.value,
            trusted=True,
            helper_epoch=1,
        )

    activate()
    store.mark_first_frame_ready(first.session_id, "ready")
    assert store.context_matches(first.session_id, context_token="token", helper_epoch=1)

    if failure == "session":
        store.mark_session_error(first.session_id, code=WebSessionErrorCode.HELPER_CLOSED, message="helper closed")
    else:
        store.mark_helper_unavailable("helper closed")
    errored = store.get_session(first.session_id)

    assert errored is not None
    assert errored.status == WebSessionStatus.ERROR
    assert errored.document_id is None
    assert store.current_context_identity(first.session_id) is None
    assert not store.context_matches(first.session_id, context_token="token", helper_epoch=1)
    assert activate().document_id is None
    assert store.mark_first_frame_ready(first.session_id, "late frame") is None
    assert budget.active_count() == 0
    second = store.create_waiting_session(_request())
    assert budget.active_count() == 1
    assert second.session_id != first.session_id


def test_error_session_keeps_faulted_slot_snapshot_after_slot_reuse() -> None:
    budget = RefreshBudget(max_active=1)
    store = WebSessionStore(max_slots=1, refresh_budget=budget)
    first = store.create_waiting_session(_request())

    errored = store.mark_session_error(
        first.session_id, code=WebSessionErrorCode.HELPER_CLOSED, message="helper closed"
    )
    second = store.create_waiting_session(replace(_request(), plugin_id="plugin.other"))
    fetched = store.get_session(first.session_id)

    assert fetched is not None
    assert errored.slot.slot_id == first.slot.slot_id
    assert errored.slot.status == WebSlotStatus.FAULTED
    assert fetched.slot.status == WebSlotStatus.FAULTED
    assert second.slot.slot_id == first.slot.slot_id
    assert second.slot.status == WebSlotStatus.RUNNING
    assert store.summary().occupied_slots == 1


def test_closed_session_keeps_stopped_slot_snapshot_after_slot_reuse() -> None:
    budget = RefreshBudget(max_active=1)
    store = WebSessionStore(max_slots=1, refresh_budget=budget)
    first = store.create_waiting_session(_request())

    closed = store.close(first.session_id)
    second = store.create_waiting_session(replace(_request(), plugin_id="plugin.other"))
    fetched = store.get_session(first.session_id)

    assert fetched is not None
    assert closed.slot.slot_id == first.slot.slot_id
    assert closed.slot.status == WebSlotStatus.STOPPED
    assert fetched.slot.status == WebSlotStatus.STOPPED
    assert second.slot.slot_id == first.slot.slot_id
    assert second.slot.status == WebSlotStatus.RUNNING
    assert store.summary().occupied_slots == 1


def test_error_session_close_does_not_release_refresh_budget_twice() -> None:
    budget = _StrictRefreshBudget(max_active=1)
    store = WebSessionStore(max_slots=1, refresh_budget=budget)
    first = store.create_waiting_session(_request())

    errored = store.mark_session_error(
        first.session_id, code=WebSessionErrorCode.HELPER_CLOSED, message="helper closed"
    )
    closed = store.close(first.session_id)

    assert errored.status == WebSessionStatus.ERROR
    assert closed.status == WebSessionStatus.ERROR
    assert budget.active_count() == 0
    assert budget.release_calls == [first.session_id]


def test_diagnostic_error_session_close_never_releases_refresh_budget() -> None:
    budget = _StrictRefreshBudget(max_active=1)
    store = WebSessionStore(max_slots=1, refresh_budget=budget)
    errored = store.create_error_session(
        _request(), code=WebSessionErrorCode.PLATFORM_UNSUPPORTED, message="unsupported"
    )

    closed = store.close(errored.session_id)

    assert closed.status == WebSessionStatus.ERROR
    assert budget.active_count() == 0
    assert budget.release_calls == []


def test_repeated_session_error_does_not_release_refresh_budget_twice() -> None:
    budget = _StrictRefreshBudget(max_active=1)
    store = WebSessionStore(max_slots=1, refresh_budget=budget)
    first = store.create_waiting_session(_request())

    errored = store.mark_session_error(
        first.session_id, code=WebSessionErrorCode.HELPER_CLOSED, message="helper closed"
    )
    repeated = store.mark_session_error(
        first.session_id, code=WebSessionErrorCode.SLOT_STATE_ERROR, message="second error"
    )

    assert errored.status == WebSessionStatus.ERROR
    assert repeated.error_code == WebSessionErrorCode.HELPER_CLOSED
    assert repeated.message == "helper closed"
    assert budget.active_count() == 0
    assert budget.release_calls == [first.session_id]


def test_helper_unavailable_releases_all_refresh_budget_slots() -> None:
    budget = RefreshBudget(max_active=2)
    store = WebSessionStore(max_slots=2, refresh_budget=budget)
    store.create_waiting_session(_request())
    store.create_waiting_session(_request())

    store.mark_helper_unavailable("helper closed")

    assert budget.active_count() == 0
    assert [session.status for session in store.list_sessions()] == [
        WebSessionStatus.ERROR,
        WebSessionStatus.ERROR,
    ]


def test_helper_unavailable_then_close_releases_refresh_budget_once_per_session() -> None:
    budget = _StrictRefreshBudget(max_active=2)
    store = WebSessionStore(max_slots=2, refresh_budget=budget)
    first = store.create_waiting_session(_request())
    second = store.create_waiting_session(replace(_request(), plugin_id="plugin.other"))

    store.mark_helper_unavailable("helper closed")
    store.close(first.session_id)
    store.close(second.session_id)

    assert budget.active_count() == 0
    assert budget.release_calls == [first.session_id, second.session_id]


def test_slot_limit_rolls_back_refresh_budget_without_releasing_existing_session() -> None:
    budget = _StrictRefreshBudget(max_active=2)
    store = WebSessionStore(max_slots=1, refresh_budget=budget)
    first = store.create_waiting_session(_request())

    with pytest.raises(WebSessionError) as exc_info:
        store.create_waiting_session(replace(_request(), plugin_id="plugin.other"))

    assert exc_info.value.code == WebSessionErrorCode.SLOT_LIMIT_REACHED
    assert budget.active_count() == 1
    assert first.session_id in budget.active_session_ids
    assert len(budget.release_calls) == 1
    assert budget.release_calls[0] != first.session_id


def test_configure_max_slots_adopts_native_capacity_before_sessions() -> None:
    store = WebSessionStore(max_slots=1)

    store.configure_max_slots(2)
    first = store.create_waiting_session(_request())
    second = store.create_waiting_session(replace(_request(), plugin_id="plugin.other"))

    assert first.slot.slot_id == 0
    assert second.slot.slot_id == 1
    assert store.summary().max_slots == 2
    assert store.summary().occupied_slots == 2


def test_configure_max_slots_ignores_native_capacity_after_slot_occupancy() -> None:
    store = WebSessionStore(max_slots=1)
    store.create_waiting_session(_request())

    store.configure_max_slots(2)

    assert store.summary().max_slots == 1
    with pytest.raises(WebSessionError) as exc_info:
        store.create_waiting_session(replace(_request(), plugin_id="plugin.other"))
    assert exc_info.value.code == WebSessionErrorCode.SLOT_LIMIT_REACHED


def test_configure_max_slots_preserves_quarantine_across_shrink_and_growth() -> None:
    slots = WebSlotTable(max_slots=2)
    first = slots.reserve("first")
    unsafe = slots.reserve("unsafe")
    assert first is not None
    assert unsafe is not None
    slots.release(first)
    slots.quarantine(unsafe, "unsafe slot")

    slots.configure_max_slots(1)
    assert slots.quarantined_count() == 0
    slots.configure_max_slots(2)

    assert slots.quarantined_count() == 1
    replacement = slots.reserve("replacement")
    assert replacement is not None
    assert replacement.slot_id == first.slot_id
    assert slots.reserve("blocked") is None


def test_web_runtime_file_switch_closes_sessions_and_preserves_running_helper() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(_request())
    pool = _FakeHelperPool()
    registry = _FakeHelperRegistry()
    bridge = _FakeSurfaceBridge()
    visible = _FakeVisibleSessions(store)

    result = _runtime(
        store=store, pool=pool, registry=registry, bridge=bridge, visible=visible
    ).prepare_for_file_switch()

    assert result.status == WebHelperStatus.RUNNING
    assert visible.closed_session_ids == [session.session_id]
    assert visible.stop_visible_slots_calls == 0
    assert visible.release_requests == [False]
    assert bridge.shutdown_calls == 0
    assert bridge.reset_draw_diagnostics_calls == 1
    assert pool.stop_all_calls == 0
    assert registry.stop_all_calls == 0
    assert store.list_sessions()[0].status == WebSessionStatus.CLOSED


def test_web_runtime_file_switch_tears_down_when_helper_is_unhealthy() -> None:
    store = WebSessionStore()
    store.create_waiting_session(_request())
    pool = _FakeHelperPool()
    registry = _FakeHelperRegistry(WebHelperStatus.START_FAILED)
    bridge = _FakeSurfaceBridge()
    visible = _FakeVisibleSessions(store)

    result = _runtime(
        store=store, pool=pool, registry=registry, bridge=bridge, visible=visible
    ).prepare_for_file_switch()

    assert result.status == WebHelperStatus.STOPPED
    assert pool.stop_all_calls == 1
    assert registry.stop_all_calls == 1


def test_web_runtime_file_switch_fail_closes_when_session_close_fails() -> None:
    store = WebSessionStore()
    store.create_waiting_session(_request())
    pool = _FakeHelperPool()
    registry = _FakeHelperRegistry()
    bridge = _FakeSurfaceBridge()
    visible = _FakeVisibleSessions(store, close_error=RuntimeError("close failed"))

    result = _runtime(
        store=store, pool=pool, registry=registry, bridge=bridge, visible=visible
    ).prepare_for_file_switch()

    assert result.status == WebHelperStatus.STOPPED
    assert visible.closed_session_ids == []
    assert pool.stop_all_calls == 1
    assert registry.stop_all_calls == 1


def test_get_session_returns_snapshot_matching_list_sessions() -> None:
    store = WebSessionStore()
    created = store.create_waiting_session(_request())

    fetched = store.get_session(created.session_id)
    listed = store.list_sessions()[0]

    assert fetched is not None
    assert fetched == listed
    assert fetched.session_id == created.session_id


def test_get_session_unknown_id_returns_none() -> None:
    store = WebSessionStore()
    store.create_waiting_session(_request())

    assert store.get_session("ses_missing") is None


def test_get_session_returns_frozen_snapshot_not_internal_record() -> None:
    store = WebSessionStore()
    created = store.create_waiting_session(_request())

    fetched = store.get_session(created.session_id)

    assert isinstance(fetched, WebSessionInfo)
    # Frozen snapshot: assignment is rejected at runtime, so a caller cannot
    # mutate live session state through the returned value.
    with pytest.raises(FrozenInstanceError):
        fetched.__setattr__("title", "mutated")


def test_get_session_returns_closed_session_consistent_with_list() -> None:
    # close() flips status to CLOSED without dropping the record, so list_sessions()
    # still surfaces it; get_session must stay consistent with that path, since the
    # replaced call sites relied on being able to fetch an already-closed session.
    store = WebSessionStore()
    created = store.create_waiting_session(_request())
    store.close(created.session_id)

    fetched = store.get_session(created.session_id)

    assert fetched is not None
    assert fetched.status == WebSessionStatus.CLOSED
    assert fetched == store.list_sessions()[0]


def test_get_session_selects_correct_session_among_many() -> None:
    store = WebSessionStore()
    first = store.create_waiting_session(_request())
    second = store.create_waiting_session(replace(_request(), plugin_id="plugin.other"))

    assert first.session_id != second.session_id
    fetched_first = store.get_session(first.session_id)
    fetched_second = store.get_session(second.session_id)

    assert fetched_first is not None
    assert fetched_second is not None
    assert fetched_first.session_id == first.session_id
    assert fetched_second.session_id == second.session_id
    assert fetched_first != fetched_second


def test_web_window_target_normalizes_window_key() -> None:
    target = create_web_window_target(plugin_id="plugin.runtime", window_key=" main ")

    assert target == WebWindowTarget(plugin_id="plugin.runtime", window_key="main")


def test_web_window_target_rejects_invalid_window_key() -> None:
    with pytest.raises(WebSessionError) as exc_info:
        create_web_window_target(plugin_id="plugin.runtime", window_key=" ")

    assert exc_info.value.code == WebSessionErrorCode.INVALID_WINDOW_KEY


def test_find_active_window_session_uses_target_identity() -> None:
    store = WebSessionStore()
    created = store.create_waiting_session(_request())
    target = create_web_window_target(plugin_id="plugin.runtime", window_key=" main ")

    assert store.find_active_window_session(target) == created
    assert (
        store.find_active_window_session(create_web_window_target(plugin_id="plugin.other", window_key="main")) is None
    )

    store.close(created.session_id)
    assert store.find_active_window_session(target) is None


def test_get_process_refresh_budget_returns_shared_instance() -> None:
    # The process-wide cap must be a singleton so it survives store re-creation;
    # repeated lookups return the same shared budget object.
    assert get_process_refresh_budget() is get_process_refresh_budget()


def test_injected_budget_is_shared_across_stores() -> None:
    # Production injects one process budget into every store (WebRuntime.create),
    # so the cap is enforced across all stores instead of resetting per store.
    budget = RefreshBudget(max_active=8)
    store_a = WebSessionStore(refresh_budget=budget)
    store_b = WebSessionStore(refresh_budget=budget)

    store_a.create_waiting_session(_request())
    store_b.create_waiting_session(_request())

    assert budget.active_count() == 2


def test_first_frame_watchdog_anchor_ignores_unrelated_activity() -> None:
    store = WebSessionStore()
    created = store.create_waiting_session(_request())

    anchor = store.first_frame_wait_started_monotonic(created.session_id)
    assert anchor is not None

    # An unrelated browser-state update bumps updated_at_monotonic but must not
    # move the dedicated first-frame anchor, so a chatty-but-stuck page cannot
    # postpone the watchdog.
    store.update_browser_state(created.session_id, title="still loading")
    assert store.first_frame_wait_started_monotonic(created.session_id) == anchor

    # Reaching the first frame clears the anchor.
    store.mark_first_frame_ready(created.session_id, "running")
    assert store.first_frame_wait_started_monotonic(created.session_id) is None

    recovering = store.mark_surface_create_requested(created.session_id, "rebuilding")
    assert recovering.status is WebSessionStatus.WAITING_CREATE_ACK
    assert recovering.loading


def test_first_frame_anchor_recycles_through_create_ack_roundtrip() -> None:
    store = WebSessionStore()
    created = store.create_waiting_session(_request())
    assert store.first_frame_wait_started_monotonic(created.session_id) is not None

    # Leaving WAITING_FIRST_FRAME clears the anchor; returning to it stamps a
    # fresh one so the watchdog window restarts for the new wait.
    store.mark_surface_create_requested(created.session_id, "waiting create ack")
    assert store.first_frame_wait_started_monotonic(created.session_id) is None

    store.mark_surface_created(created.session_id, "surface created")
    assert store.first_frame_wait_started_monotonic(created.session_id) is not None
