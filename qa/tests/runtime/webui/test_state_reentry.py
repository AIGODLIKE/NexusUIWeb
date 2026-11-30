from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import NamedTuple

import pytest

from nexus_web.cef.page_data import PageDataWrite
from nexus_web.client_context import create_client_context
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.public import WebStateContext, WebStateHandler, WebStateQuery
from nexus_web.runtime.webui.bridge import WebUIBridge, create_webui_bridge
from nexus_web.runtime.webui.host_message import HostMessage
from nexus_web.runtime.webui.protocol import WebUIResponse, WebUIStateRequest
from nexus_web.runtime.webui.protocol_base import JSONValue, WebUIErrorCode, WebUIProtocolError
from nexus_web.runtime.webui.state.registry import StateProviderSchema
from nexus_web.runtime.webui.state.scheduler import WebUIStateScheduler
from nexus_web.runtime.webui.state.types import StateReconcileRequest
from qa.tests._webui_tokens import NEXUS_WEB_STATE_PLUGIN_READ
from qa.tests.runtime.webui._protocol_fakes import WebSessionStore, _webui_session_request

_STATE_KEY = "plugin.reentry"


class _StateHarness(NamedTuple):
    session: WebSessionInfo
    scheduler: WebUIStateScheduler
    bridge: WebUIBridge


@pytest.fixture
def state_harness() -> Iterator[_StateHarness]:
    session = WebSessionStore().create_waiting_session(
        _webui_session_request(plugin_id="plugin.state_reentry", client_key="client.state_reentry")
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    try:
        yield _StateHarness(session, WebUIStateScheduler(clock=lambda: 0.0), create_webui_bridge(context))
    finally:
        context.unregister()


def _register_provider(bridge: WebUIBridge, handler: WebStateHandler) -> None:
    bridge.state(
        _STATE_KEY,
        handler,
        schema=StateProviderSchema(
            fields={"value": {"type": "number"}},
            default_fields=("value",),
            permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
        ),
    )


def _request(
    scheduler: WebUIStateScheduler,
    session: WebSessionInfo,
    request_id: str,
    *,
    unsubscribe: str | None = None,
) -> tuple[WebUIResponse, tuple[HostMessage, ...]]:
    assert session.document_id is not None
    return scheduler.handle_request(
        session=session,
        request=WebUIStateRequest(
            request_id=request_id,
            session_id=session.session_id,
            document_id=session.document_id,
            method="state.subscribe" if unsubscribe is None else "state.unsubscribe",
            key=_STATE_KEY if unsubscribe is None else None,
            query=None,
            subscription_id=unsubscribe,
        ),
        origin="local_plugin:test",
    )


def _subscription_id(response: WebUIResponse) -> str:
    assert response.error is None and isinstance(response.result, dict)
    subscription_id = response.result["subscriptionId"]
    assert isinstance(subscription_id, str)
    return subscription_id


def _force_reconcile(scheduler: WebUIStateScheduler, session: WebSessionInfo) -> None:
    assert session.document_id is not None
    assert (
        scheduler.queue_forced_reconcile(
            StateReconcileRequest(
                plugin_id=session.plugin_id,
                client_key=session.client_key,
                surface_id=session.surface_id,
                session_id=session.session_id,
                document_id=session.document_id,
                connection_epoch=session.connection_epoch,
                state_keys=(_STATE_KEY,),
            )
        )
        == 1
    )


@pytest.mark.parametrize("phase", ["initial", "hidden_flush", "forced_replay"])
def test_provider_disposal_cannot_restore_subscription(state_harness: _StateHarness, phase: str) -> None:
    session, scheduler, bridge = state_harness
    calls = 0

    def handler(_query: WebStateQuery, _context: WebStateContext) -> JSONValue:
        nonlocal calls
        calls += 1
        if phase != "forced_replay" or calls == 3:
            bridge.dispose()
        return {"item": {"value": 1}}

    _register_provider(bridge, handler)
    subscribe_session = (
        replace(session, hidden=True, status=WebSessionStatus.HIDDEN) if phase == "hidden_flush" else session
    )
    response, messages = _request(scheduler, subscribe_session, "subscribe")
    if phase == "initial":
        assert response.error is not None and response.error["code"] == WebUIErrorCode.SUBSCRIPTION_NOT_FOUND
        assert not messages
    else:
        _subscription_id(response)
        if phase == "forced_replay":
            _force_reconcile(scheduler, session)
        assert scheduler.flush_session(session=session) == ()
    assert calls == (3 if phase == "forced_replay" else 1)
    assert scheduler._subscriptions == {}
    assert scheduler.next_state_flush_delay() is None


@pytest.mark.parametrize("phase", ["duplicate", "dirty"])
def test_stale_provider_cannot_overwrite_replacement(state_harness: _StateHarness, phase: str) -> None:
    session, scheduler, bridge = state_harness
    calls = 0
    original_id = ""
    replacement_id = ""

    def handler(_query: WebStateQuery, _context: WebStateContext) -> JSONValue:
        nonlocal calls, replacement_id
        calls += 1
        if calls == 2:
            removed, _ = _request(scheduler, session, "unsubscribe", unsubscribe=original_id)
            assert removed.result == {"unsubscribed": True}
            replacement, _ = _request(scheduler, session, "replacement")
            replacement_id = _subscription_id(replacement)
            if phase == "duplicate":
                raise WebUIProtocolError(WebUIErrorCode.PROVIDER_FAILED, "Old provider result failed.")
        return {"item": {"value": calls}}

    _register_provider(bridge, handler)
    response, _ = _request(scheduler, session, "first")
    original_id = _subscription_id(response)
    if phase == "duplicate":
        response, messages = _request(scheduler, session, "duplicate")
        assert response.error is not None and response.error["code"] == WebUIErrorCode.SUBSCRIPTION_NOT_FOUND
    else:
        assert (
            scheduler.invalidate_state(plugin_id=session.plugin_id, client_key=session.client_key, key=_STATE_KEY) == 1
        )
        messages = scheduler.flush_session(session=session)
    assert messages == ()
    assert replacement_id and replacement_id != original_id
    assert set(scheduler._subscriptions) == {replacement_id}
    removed, _ = _request(scheduler, session, "remove-replacement", unsubscribe=replacement_id)
    assert removed.result == {"unsubscribed": True}


def test_first_subscription_only_counts_the_request_that_commits(state_harness: _StateHarness) -> None:
    session, scheduler, bridge = state_harness
    nested_id: str | None = None
    calls = 0

    def handler(_query: WebStateQuery, _context: WebStateContext) -> JSONValue:
        nonlocal calls, nested_id
        calls += 1
        if calls == 1:
            nested, _ = _request(scheduler, session, "nested")
            nested_id = _subscription_id(nested)
        return {"item": {"value": 1}}

    _register_provider(bridge, handler)
    response, messages = _request(scheduler, session, "first")
    assert response.error is not None and response.error["code"] == WebUIErrorCode.SUBSCRIPTION_NOT_FOUND
    assert messages == () and nested_id is not None
    removed, _ = _request(scheduler, session, "remove-nested", unsubscribe=nested_id)
    assert removed.result == {"unsubscribed": True}


@pytest.mark.parametrize("result", ["accepted", "would_block"])
def test_snapshot_admission_cannot_recreate_cleared_state(state_harness: _StateHarness, result: PageDataWrite) -> None:
    session, scheduler, bridge = state_harness
    _register_provider(bridge, lambda _query, _context: {"item": {"value": 1}})
    hidden = replace(session, hidden=True, status=WebSessionStatus.HIDDEN)
    response, _ = _request(scheduler, hidden, "hidden")
    subscription_id = _subscription_id(response)
    attempted: list[HostMessage] = []

    def accept(message: HostMessage) -> PageDataWrite:
        attempted.append(message)
        removed, _ = _request(scheduler, session, "unsubscribe", unsubscribe=subscription_id)
        assert removed.result == {"unsubscribed": True}
        return result

    messages = scheduler.flush_session(session=session, accept=accept)
    assert len(attempted) == 1 and attempted[0].kind == "state.snapshot"
    assert messages == (tuple(attempted) if result == "accepted" else ())
    assert scheduler._subscriptions == {}
    assert scheduler._last_state_push_times == {}
    assert scheduler.next_state_flush_delay() is None


def test_refresh_preserves_reentrant_invalidation_and_forced_reconcile(state_harness: _StateHarness) -> None:
    session, scheduler, bridge = state_harness
    calls = 0

    def handler(_query: WebStateQuery, _context: WebStateContext) -> JSONValue:
        nonlocal calls
        calls += 1
        if calls == 1:
            bridge.state.invalidate(_STATE_KEY)
        return {"item": {"value": calls}}

    def accept(_message: HostMessage) -> PageDataWrite:
        _force_reconcile(scheduler, session)
        return "accepted"

    _register_provider(bridge, handler)
    hidden = replace(session, hidden=True, status=WebSessionStatus.HIDDEN)
    response, _ = _request(scheduler, hidden, "hidden")
    _subscription_id(response)
    assert len(scheduler.flush_session(session=session)) == 1
    assert scheduler.next_state_flush_delay() is not None

    _force_reconcile(scheduler, session)
    assert len(scheduler.flush_session(session=session, accept=accept)) == 1
    assert scheduler.next_state_flush_delay() == 0.0
    (reconciled,) = scheduler.flush_session(session=session)
    assert isinstance(reconciled.payload, dict) and reconciled.payload["forceReconcile"] is True
    assert reconciled.payload["snapshot"] == {"snapshotRevision": 3, "item": {"value": 3}}
    assert scheduler.next_state_flush_delay() is None


def test_reconcile_follows_accepted_revision_after_reference_count_changes(state_harness: _StateHarness) -> None:
    session, scheduler, bridge = state_harness
    value = 1
    _register_provider(bridge, lambda _query, _context: {"item": {"value": value}})
    response, _ = _request(scheduler, session, "first")
    subscription_id = _subscription_id(response)

    def accept(_message: HostMessage) -> PageDataWrite:
        nonlocal value
        value = 1
        duplicate, _ = _request(scheduler, session, "duplicate")
        assert _subscription_id(duplicate) == subscription_id
        return "accepted"

    value = 2
    _force_reconcile(scheduler, session)
    (accepted,) = scheduler.flush_session(session=session, accept=accept)
    assert isinstance(accepted.payload, dict)
    assert accepted.payload["snapshot"] == {"snapshotRevision": 2, "item": {"value": 2}}
    (reconciled,) = scheduler.flush_session(session=session)
    assert isinstance(reconciled.payload, dict)
    assert reconciled.payload["snapshot"] == {"snapshotRevision": 3, "item": {"value": 1}}
    removed, _ = _request(scheduler, session, "remove-one", unsubscribe=subscription_id)
    assert removed.result == {"unsubscribed": False}
    removed, _ = _request(scheduler, session, "remove-two", unsubscribe=subscription_id)
    assert removed.result == {"unsubscribed": True}


def test_failed_snapshot_admission_preserves_pending_reconcile(state_harness: _StateHarness) -> None:
    session, scheduler, bridge = state_harness
    _register_provider(bridge, lambda _query, _context: {"item": {"value": 1}})
    response, _ = _request(scheduler, session, "first")
    _subscription_id(response)
    _force_reconcile(scheduler, session)

    def fail(_message: HostMessage) -> PageDataWrite:
        raise OSError("page channel write failed")

    with pytest.raises(OSError, match="page channel write failed"):
        scheduler.flush_session(session=session, accept=fail)
    assert scheduler.next_state_flush_delay() == 0.0
    (reconciled,) = scheduler.flush_session(session=session)
    assert isinstance(reconciled.payload, dict) and reconciled.payload["forceReconcile"] is True
