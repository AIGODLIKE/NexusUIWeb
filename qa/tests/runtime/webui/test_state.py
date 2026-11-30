from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

from nexus_web.client_context import create_client_context
from nexus_web.contracts.session import WebSessionRequest, WebSessionStatus
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.public import WebStateContext, WebStateQuery
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui.action.registry import (
    WebUIActionDispatchContext,
    dispatch_webui_action,
)
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.budget import RATE_LIMIT_PER_WINDOW
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.protocol import WebUIActionRequest, WebUIStateRequest
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    WebUIProtocolError,
    encode_base64_json,
)
from nexus_web.runtime.webui.state.registry import StateProviderSchema, canonicalize_state_query, get_state_snapshot
from nexus_web.runtime.webui.state.scheduler import WebUIStateScheduler
from qa.tests._webui_tokens import (
    NEXUS_WEB_STATE_PLUGIN_READ,
)
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _action_request,
    _context_event,
    _decode_host_message_batch,
    _decode_last_action_response,
    _decode_last_webui_response,
    _FakeWebUIHelper,
    _register_demo_state,
    _state_request,
    _subscribe_state,
    _subscribe_state_key,
    _unsubscribe_state,
    _webui_session_request,
)
from qa.tests.runtime.webui._session_host_port_fake import FakeWebSessionHostPort


def test_webui_state_query_canonicalization_sorts_fields_and_object_keys() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_canonical",
            client_key="client.webui_state_canonical",
        )
    )
    context = _register_demo_state(session)
    try:
        canonical = canonicalize_state_query(
            "plugin.demo",
            {
                "filter": {"status": "ready"},
                "fields": ["status", "id", "status"],
                "sort": [{"field": "status", "direction": "asc"}, "id"],
            },
            plugin_id=session.plugin_id,
            client_key=session.client_key,
        )
    finally:
        context.unregister()

    assert canonical.query == {
        "fields": ["id", "status"],
        "filter": {"status": "ready"},
        "sort": [{"direction": "asc", "field": "status"}, "id"],
    }
    assert canonical.canonical_key == (
        'plugin.demo:{"fields":["id","status"],"filter":{"status":"ready"},'
        '"sort":[{"direction":"asc","field":"status"},"id"]}'
    )


def test_webui_state_get_returns_mock_snapshot_with_canonical_key() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state",
            client_key="client.webui_state",
        )
    )
    context = _register_demo_state(session)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-get",
                        method="state.get",
                        key="plugin.demo",
                        query={"fields": ["status", "id", "status"]},
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()

    assert count == 1
    assert response["ok"] is True
    assert response["channel"] == "state"
    assert response["method"] == "state.get"
    result = cast(dict[str, JSONValue], response["result"])
    assert result["canonicalKey"] == 'plugin.demo:{"fields":["id","status"]}'
    snapshot = cast(dict[str, JSONValue], result["snapshot"])
    assert snapshot["snapshotRevision"] == 1
    assert snapshot["item"] == {"id": "plugin.demo", "status": "ready"}


def test_webui_state_describe_allows_missing_key() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_describe",
            client_key="client.webui_state_describe",
        )
    )
    context = _register_demo_state(session)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-describe",
                        method="state.describe",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()

    assert count == 1
    assert response["ok"] is True
    assert response["channel"] == "state"
    assert response["method"] == "state.describe"
    result = cast(dict[str, JSONValue], response["result"])
    states = cast(list[JSONValue], result["states"])
    keys = [cast(dict[str, JSONValue], state)["key"] for state in states]
    assert "plugin.demo" in keys


def test_webui_state_describe_lists_providers_for_trusted_local_document() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_describe_visible",
            client_key="client.webui_state_describe_visible",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(context)
    bridge.state(
        "plugin.visible",
        lambda query, state_context: {"item": {"id": "plugin.visible"}},
        schema=StateProviderSchema(
            fields={"id": {"type": "string"}},
            default_fields=("id",),
            permissions=(),
        ),
    )
    bridge.state(
        "plugin.hidden",
        lambda query, state_context: {"item": {"id": "plugin.hidden"}},
        schema=StateProviderSchema(
            fields={"id": {"type": "string"}},
            default_fields=("id",),
            permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
        ),
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-describe-authorized",
                        method="state.describe",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()

    assert count == 1
    assert response["ok"] is True
    result = cast(dict[str, JSONValue], response["result"])
    states = cast(list[JSONValue], result["states"])
    plugin_keys = sorted(
        cast(str, cast(dict[str, JSONValue], state)["key"])
        for state in states
        if str(cast(dict[str, JSONValue], state)["key"]).startswith("plugin.")
    )
    assert plugin_keys == ["plugin.hidden", "plugin.visible"]


def test_webui_state_describe_rejects_unknown_key() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_describe_unknown",
            client_key="client.webui_state_describe_unknown",
        )
    )
    context = _register_demo_state(session)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-describe-unknown",
                        method="state.describe",
                        key="plugin.unknown",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()
    error = cast(dict[str, JSONValue], response["error"])

    assert count == 1
    assert response["ok"] is False
    assert error["code"] == WebUIErrorCode.STATE_NOT_FOUND.value


def test_webui_state_subscribe_pushes_initial_snapshot_over_host_message() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_sub",
            client_key="client.webui_state_sub",
        )
    )
    context = _register_demo_state(session)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-subscribe",
                        method="state.subscribe",
                        key="plugin.demo",
                        query={"fields": ["id", "type"]},
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
        host_messages = _decode_host_message_batch(helper.sent_page_data[0][1])
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()

    assert count == 1
    assert response["ok"] is True
    assert response["channel"] == "state"
    assert response["method"] == "state.subscribe"
    result = cast(dict[str, JSONValue], response["result"])
    subscription_id = result["subscriptionId"]
    assert isinstance(subscription_id, str)
    assert result["canonicalKey"] == 'plugin.demo:{"fields":["id","type"]}'
    assert set(result) == {"subscriptionId", "canonicalKey"}
    pushed = host_messages[0]
    assert pushed["channel"] == "state"
    assert pushed["kind"] == "state.snapshot"
    payload = cast(dict[str, JSONValue], pushed["payload"])
    assert payload["subscriptionId"] == subscription_id
    assert payload["canonicalKey"] == 'plugin.demo:{"fields":["id","type"]}'
    assert "snapshotRevision" not in payload
    snapshot = cast(dict[str, JSONValue], payload["snapshot"])
    assert snapshot["snapshotRevision"] == 1
    assert snapshot["item"] == {"id": "plugin.demo", "type": "mock"}


def test_webui_state_rejects_wrong_session() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_state_wrong_session",
            client_key="client.webui_state_wrong_session",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    request = _state_request(
        session=session,
        request_id="request-state-wrong-session",
        method="state.get",
        key="plugin.demo",
    )
    request["sessionId"] = "session.stale"
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(request),
                surface_id=session.surface_id,
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
    response = _decode_last_webui_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert count == 1
    assert response["ok"] is False
    assert response["channel"] == "state"
    assert response["method"] == "state.get"
    assert error["code"] == WebUIErrorCode.SESSION_CLOSED.value


def test_webui_state_subscriptions_are_cleared_on_document_rotate() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_rotate",
            client_key="client.webui_state_rotate",
        )
    )
    context = _register_demo_state(session)
    original_document_id = session.document_id
    assert isinstance(original_document_id, str)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    subscribe_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-rotate-subscribe",
                        method="state.subscribe",
                        key="plugin.demo",
                        query=None,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    try:
        assert pump.pump_session(session, subscribe_helper) == 1
        subscription_response = _decode_last_webui_response(subscribe_helper)
        subscription_id = cast(dict[str, JSONValue], subscription_response["result"])["subscriptionId"]
        assert isinstance(subscription_id, str)

        rotate_helper = _FakeWebUIHelper(
            (
                _context_event(
                    session=session,
                    sequence=2,
                    kind="context_created",
                    document_id=f"doc_fresh_{session.session_id}",
                    context_token=f"ctx_fresh_{session.session_id}",
                    url="file:///tmp/index.html?fresh=1",
                    trusted=True,
                ),
            )
        )
        assert pump.pump_session(session, rotate_helper) == 1
        assert rotate_helper.sent_page_data == []

        rotated = store.get_session(session.session_id)
        assert rotated is not None
        assert rotated.document_id != original_document_id
        late_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=3,
                    kind="ordered",
                    payload=encode_base64_json(
                        {
                            "protocolVersion": 1,
                            "messageType": "request",
                            "channel": "state",
                            "method": "state.unsubscribe",
                            "requestId": "request-state-late-unsubscribe",
                            "sessionId": session.session_id,
                            "documentId": original_document_id,
                            "subscriptionId": subscription_id,
                        }
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )
        assert pump.pump_session(rotated, late_helper) == 0
        assert late_helper.sent_page_data == []
    finally:
        context.unregister()


def test_webui_state_duplicate_subscribe_refcounts_host_subscription() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_refcount",
            client_key="client.webui_state_refcount",
        )
    )
    context = _register_demo_state(session)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())

    try:
        first_id = _subscribe_state(pump, session, request_id="request-state-refcount-1")
        second_id = _subscribe_state(pump, session, request_id="request-state-refcount-2")

        assert second_id == first_id
        first_unsubscribe = _unsubscribe_state(
            pump,
            session,
            request_id="request-state-refcount-unsub-1",
            subscription_id=first_id,
        )
        second_unsubscribe = _unsubscribe_state(
            pump,
            session,
            request_id="request-state-refcount-unsub-2",
            subscription_id=first_id,
        )
        assert first_unsubscribe == {"unsubscribed": False}
        assert second_unsubscribe == {"unsubscribed": True}
    finally:
        context.unregister()


def test_webui_state_duplicate_subscribe_failure_preserves_existing_subscription() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_refcount_failure",
            client_key="client.webui_state_refcount_failure",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(context)
    calls = 0

    def handler(query: WebStateQuery, state_context: WebStateContext) -> JSONValue:
        nonlocal calls
        del query, state_context
        calls += 1
        if calls == 2:
            raise WebUIProtocolError(WebUIErrorCode.PROVIDER_FAILED, "WebUI state provider failed transiently.")
        return {"item": {"id": "plugin.flaky", "status": "ready"}}

    bridge.state(
        "plugin.flaky",
        handler,
        schema=StateProviderSchema(
            fields={"id": {"type": "string"}, "status": {"type": "string"}},
            default_fields=("id", "status"),
            permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
        ),
    )
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())

    try:
        first = _subscribe_state_key(
            pump,
            session,
            request_id="request-state-flaky-1",
            key="plugin.flaky",
        )
        failed_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=1,
                    kind="ordered",
                    payload=encode_base64_json(
                        _state_request(
                            session=session,
                            request_id="request-state-flaky-2",
                            method="state.subscribe",
                            key="plugin.flaky",
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        assert pump.pump_session(session, failed_helper) == 1
        failed_response = _decode_last_webui_response(failed_helper)
        failed_error = cast(dict[str, JSONValue], failed_response["error"])
        assert failed_error["code"] == WebUIErrorCode.PROVIDER_FAILED.value
        assert _unsubscribe_state(
            pump,
            session,
            request_id="request-state-flaky-unsubscribe",
            subscription_id=first,
        ) == {"unsubscribed": True}
    finally:
        context.unregister()


def test_webui_plugin_state_keeps_requested_sensitive_fields() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_sensitivity",
            client_key="client.webui_state_sensitivity",
        )
    )
    context = _register_demo_state(session)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-sensitive",
                        method="state.get",
                        key="plugin.demo",
                        query={"fields": ["id", "secret"]},
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    try:
        assert (
            WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
        )
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()

    snapshot = cast(dict[str, JSONValue], cast(dict[str, JSONValue], response["result"])["snapshot"])
    assert snapshot["item"] == {"id": "plugin.demo", "secret": "hidden"}


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("status", {"status": "ready"}),
        ("items", {"items": [{"name": "first"}, {"name": "second"}]}),
    ],
)
def test_webui_plugin_item_state_projects_items_as_a_field(field: str, expected: dict[str, JSONValue]) -> None:
    context = create_client_context(plugin_id="plugin.webui_state_items", client_key="client.webui_state_items")
    bridge = create_webui_bridge(context)

    def handler(_query: WebStateQuery, _context: WebStateContext) -> JSONValue:
        return {"item": {"status": "ready", "items": [{"name": "first"}, {"name": "second"}]}}

    try:
        bridge.state(
            "plugin.demo",
            handler,
            schema=StateProviderSchema(
                shape="item",
                fields={"status": {"type": "string"}, "items": {"type": "array"}},
            ),
        )
        snapshot = get_state_snapshot(
            "plugin.demo",
            {"fields": [field], "limit": 1},
            plugin_id=context.plugin_id,
            client_key=context.client_key,
            origin="local",
            window_key=None,
        )
    finally:
        context.unregister()

    assert snapshot.snapshot["item"] == expected


def test_webui_state_accepts_trusted_local_document() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_trusted_local_allowed",
            client_key="client.webui_state_trusted_local_allowed",
        )
    )
    context = _register_demo_state(session)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-trusted-local-allowed",
                        method="state.get",
                        key="plugin.demo",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    try:
        assert (
            WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
        )
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()

    assert response["ok"] is True
    snapshot = cast(dict[str, JSONValue], cast(dict[str, JSONValue], response["result"])["snapshot"])
    assert snapshot["item"] == {"id": "plugin.demo", "type": "mock", "status": "ready"}


def test_webui_action_invalidates_plugin_state_subscription() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_invalidates",
            client_key="client.webui_state_invalidates",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(context)
    counter = {"value": 0}

    def _demo_state(query: WebStateQuery, state_context: WebStateContext) -> JSONValue:
        del query, state_context
        return {"item": {"id": "plugin.demo", "value": counter["value"]}}

    def _refresh(payload: JSONValue, action_context: object) -> JSONValue:
        del payload, action_context
        counter["value"] += 1
        return {"ok": True}

    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    try:
        bridge.state(
            "plugin.demo",
            _demo_state,
            schema=StateProviderSchema(
                fields={"id": {"type": "string"}, "value": {"type": "number"}},
                default_fields=("id", "value"),
                permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
            ),
        )
        bridge.action("plugin.demo_refresh", _refresh, invalidates=("plugin.demo",))
        _subscribe_state(pump, session, request_id="request-state-invalidates-sub")
        action_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=2,
                    kind="ordered",
                    payload=encode_base64_json(
                        _action_request(
                            session=session,
                            request_id="request-state-invalidates-action",
                            name="plugin.demo_refresh",
                            payload={},
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        assert pump.pump_session(session, action_helper) == 1
        host_messages = _decode_host_message_batch(action_helper.sent_page_data[0][1])
        assert action_helper.sent_page_data[0][1][0].coalesce_key
        response = _decode_last_action_response(action_helper)
    finally:
        context.unregister()

    assert response["ok"] is True
    snapshot = cast(dict[str, JSONValue], cast(dict[str, JSONValue], host_messages[0]["payload"])["snapshot"])
    assert snapshot["snapshotRevision"] == 2
    item = cast(dict[str, JSONValue], snapshot["item"])
    assert item["value"] == 1


def test_webui_action_invalidate_without_content_change_skips_push() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_no_change",
            client_key="client.webui_state_no_change",
        )
    )
    state_context = _register_demo_state(session)
    action_context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    try:
        create_webui_bridge(action_context).action(
            "plugin.demo_refresh",
            lambda payload, action_context: {"ok": True},
            invalidates=("plugin.demo",),
        )
        _subscribe_state(pump, session, request_id="request-state-no-change-sub")
        action_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=2,
                    kind="ordered",
                    payload=encode_base64_json(
                        _action_request(
                            session=session,
                            request_id="request-state-no-change-action",
                            name="plugin.demo_refresh",
                            payload={},
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        assert pump.pump_session(session, action_helper) == 1
        response = _decode_last_action_response(action_helper)
    finally:
        action_context.unregister()
        state_context.unregister()

    assert response["ok"] is True
    # The provider projection did not change, so no snapshot goes out and the
    # outward revision (and with it any page-held guard) stays put.
    assert all(item.route != "host" for _, batch in action_helper.sent_page_data for item in batch)


def test_webui_hidden_session_delays_state_snapshots_until_visible_flush() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_hidden",
            client_key="client.webui_state_hidden",
        )
    )
    hidden = replace(session, hidden=True, status=WebSessionStatus.HIDDEN, message="hidden")
    context = _register_demo_state(session)
    scheduler = WebUIStateScheduler()
    request = WebUIStateRequest(
        request_id="request-state-hidden-sub",
        session_id=hidden.session_id,
        document_id=hidden.document_id or "",
        method="state.subscribe",
        key="plugin.demo",
        query=None,
        subscription_id=None,
    )
    try:
        response, messages = scheduler.handle_request(session=hidden, request=request, origin="local_plugin:test")
        assert messages == ()
        visible = replace(session, hidden=False, status=WebSessionStatus.RUNNING, message="visible")
        assert scheduler.flush_session(session=visible, accept=lambda message: "would_block") == ()
        host_messages = scheduler.flush_session(session=visible)
    finally:
        context.unregister()

    assert response.result is not None
    assert host_messages[0].kind == "state.snapshot"
    assert not host_messages[0].coalesce_key


def test_webui_large_state_snapshot_is_narrowed_before_push() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_large",
            client_key="client.webui_state_large",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(context)

    def handler(query: WebStateQuery, state_context: WebStateContext) -> JSONValue:
        del state_context
        limit = query.limit or 10
        return {
            "items": [
                {
                    "id": f"item-{index}",
                    "title": "x" * 9000,
                }
                for index in range(limit)
            ]
        }

    bridge.state(
        "plugin.demo",
        handler,
        schema=StateProviderSchema(
            shape="list",
            fields={"id": {"type": "string"}, "title": {"type": "string"}},
            default_fields=("id", "title"),
            default_limit=5,
            max_limit=5,
            permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
        ),
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-large",
                        method="state.subscribe",
                        key="plugin.demo",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    try:
        assert (
            WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
        )
        host_messages = _decode_host_message_batch(helper.sent_page_data[0][1])
    finally:
        context.unregister()

    payload = cast(dict[str, JSONValue], host_messages[0]["payload"])
    snapshot = cast(dict[str, JSONValue], payload["snapshot"])
    items = cast(list[JSONValue], snapshot["items"])
    assert snapshot["truncated"] is True
    assert cast(dict[str, JSONValue], items[0]) == {"id": "item-0"}


def test_webui_initial_state_error_rejects_subscription_and_releases_host_subscription() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_error_release",
            client_key="client.webui_state_error_release",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(context)
    bridge.state(
        "plugin.demo",
        lambda query, state_context: {"item": {"body": "x" * 40000}},
        schema=StateProviderSchema(
            fields={"body": {"type": "string"}},
            default_fields=("body",),
            permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
        ),
    )
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id="request-state-error-release",
                        method="state.subscribe",
                        key="plugin.demo",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    try:
        assert pump.pump_session(session, helper) == 1
        response = _decode_last_webui_response(helper)
    finally:
        context.unregister()

    error = cast(dict[str, JSONValue], response["error"])
    assert response["ok"] is False
    assert error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
    assert all(item.route != "host" for _, batch in helper.sent_page_data for item in batch)
    assert pump.state_scheduler._subscriptions == {}


def test_webui_action_and_state_share_document_request_budget() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_budget_shared",
            client_key="client.webui_budget_shared",
        )
    )
    context = _register_demo_state(session)
    bridge = create_webui_bridge(context)
    bridge.action("plugin.consume_budget", lambda payload, action_context: {"ok": True})
    scheduler = WebUIStateScheduler()
    document_id = session.document_id
    assert isinstance(document_id, str)
    try:
        for index in range(RATE_LIMIT_PER_WINDOW):
            response = dispatch_webui_action(
                context=WebUIActionDispatchContext(
                    plugin_id=session.plugin_id,
                    client_key=session.client_key,
                    session_id=session.session_id,
                    document_id=document_id,
                    surface_id=session.surface_id,
                    window_key=session.window_key,
                    origin="local_plugin:test",
                ),
                request=WebUIActionRequest(
                    request_id=f"request-budget-shared-{index}",
                    session_id=session.session_id,
                    document_id=document_id,
                    name="plugin.consume_budget",
                    payload=None,
                ),
            ).response
            assert response.error is None

        state_response, _messages = scheduler.handle_request(
            session=session,
            origin="local_plugin:test",
            request=WebUIStateRequest(
                request_id="request-budget-shared-state",
                session_id=session.session_id,
                document_id=document_id,
                method="state.get",
                key="plugin.demo",
                query=None,
                subscription_id=None,
            ),
        )
    finally:
        context.unregister()

    assert state_response.error is not None
    assert state_response.error["code"] == WebUIErrorCode.RATE_LIMITED.value
