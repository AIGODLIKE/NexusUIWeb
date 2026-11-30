from __future__ import annotations

from contextvars import copy_context
from threading import Event, Thread
from typing import SupportsIndex, cast

from typing_extensions import override

from nexus_web.client_context import create_client_context
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui import event_dispatch as event_dispatch_module
from nexus_web.runtime.webui.action.registry import (
    WebUIActionContext,
    discard_webui_request_budgets,
)
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.event_dispatch import (
    MAX_EVENT_SUBSCRIPTIONS_PER_DOCUMENT,
    event_subscription_count,
    flush_event_messages,
)
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.host_message import (
    HostMessage,
)
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    encode_base64_json,
)
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _action_request,
    _decode_host_message_batch,
    _decode_last_webui_response,
    _decode_webui_response_data,
    _event_request,
    _FakeWebUIHelper,
    _subscribe_event,
    _unsubscribe_event,
    _webui_session_request,
)
from qa.tests.runtime.webui._session_host_port_fake import FakeWebSessionHostPort


def test_webui_event_subscribe_and_bridge_emit_deliver_host_message() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event",
            client_key="client.webui_event",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    try:
        bridge = create_webui_bridge(context)
        subscribe_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=1,
                    kind="ordered",
                    payload=encode_base64_json(
                        _event_request(
                            session=session,
                            request_id="request-event-subscribe",
                            method="event.subscribe",
                            name="plugin.toast",
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        assert pump.pump_session(session, subscribe_helper) == 1
        response = _decode_last_webui_response(subscribe_helper)
        result = cast(dict[str, JSONValue], response["result"])
        subscription_id = result["subscriptionId"]
        assert isinstance(subscription_id, str)
        assert result == {"subscriptionId": subscription_id, "name": "plugin.toast"}

        bridge.event.emit("plugin.toast", {"message": "Saved"})
        flush_helper = _FakeWebUIHelper(())
        assert pump.pump_session(session, flush_helper) == 1
        messages = [
            message for _, batch in flush_helper.sent_page_data for message in _decode_host_message_batch(batch)
        ]
    finally:
        context.unregister()

    assert len(messages) == 1
    message = messages[0]
    assert message["channel"] == "event"
    assert message["kind"] == "event.emit"
    payload = cast(dict[str, JSONValue], message["payload"])
    assert payload["subscriptionId"] == subscription_id
    assert payload["name"] == "plugin.toast"
    assert payload["payload"] == {"message": "Saved"}
    assert payload["dropped"] is False
    assert payload["connectionEpoch"] == session.connection_epoch


def test_webui_event_unsubscribe_stops_host_event_generation() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_unsubscribe",
            client_key="client.webui_event_unsubscribe",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    try:
        bridge = create_webui_bridge(context)
        subscription_id = _subscribe_event(
            pump,
            session,
            request_id="request-event-unsubscribe-subscribe",
            name="plugin.toast",
        )
        unsubscribe_result = _unsubscribe_event(
            pump,
            session,
            request_id="request-event-unsubscribe",
            subscription_id=subscription_id,
        )

        bridge.event.emit("plugin.toast", {"message": "Late"})
        flush_helper = _FakeWebUIHelper(())
        assert pump.pump_session(session, flush_helper) == 0
    finally:
        context.unregister()

    assert unsubscribe_result == {"unsubscribed": True}
    assert flush_helper.sent_page_data == []


def test_webui_event_subscribe_accepts_trusted_local_document() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_trusted_local",
            client_key="client.webui_event_trusted_local",
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id="request-event-trusted-local",
                        method="event.subscribe",
                        name="plugin.toast",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)

    assert response["ok"] is True
    assert response["channel"] == "event"
    assert response["method"] == "event.subscribe"
    result = cast(dict[str, JSONValue], response["result"])
    assert result["name"] == "plugin.toast"
    assert isinstance(result["subscriptionId"], str)


def test_webui_event_queue_overflow_marks_next_delivered_event_dropped() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_overflow",
            client_key="client.webui_event_overflow",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    try:
        bridge = create_webui_bridge(context)
        _subscribe_event(
            pump,
            session,
            request_id="request-event-overflow-subscribe",
            name="plugin.toast",
        )

        for index in range(130):
            bridge.event.emit("plugin.toast", {"index": index})
        flush_helper = _FakeWebUIHelper(())
        assert pump.pump_session(session, flush_helper) == 128
        messages = [
            message for _, batch in flush_helper.sent_page_data for message in _decode_host_message_batch(batch)
        ]
    finally:
        context.unregister()

    assert len(messages) == 128
    first_payload = cast(dict[str, JSONValue], messages[0]["payload"])
    first_event = cast(dict[str, JSONValue], first_payload["payload"])
    assert first_payload["dropped"] is True
    assert first_event["index"] == 2
    last_payload = cast(dict[str, JSONValue], messages[-1]["payload"])
    last_event = cast(dict[str, JSONValue], last_payload["payload"])
    assert last_event["index"] == 129


def test_webui_event_flush_keeps_events_emitted_during_pending_consumption() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_concurrent",
            client_key="client.webui_event_concurrent",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    try:
        bridge = create_webui_bridge(context)
        subscription_id = _subscribe_event(
            pump,
            session,
            request_id="request-event-concurrent-subscribe",
            name="plugin.toast",
        )
        bridge.event.emit("plugin.toast", {"index": 0})
        subscription = event_dispatch_module._subscriptions()[subscription_id]
        start_emit = Event()
        emitted = Event()

        class _ConcurrentEmitList(list[HostMessage]):
            _triggered = False

            @override
            def pop(self, index: SupportsIndex = -1) -> HostMessage:
                if not self._triggered:
                    self._triggered = True
                    start_emit.set()
                    emitted.wait(0.2)
                return super().pop(index)

        subscription.pending_messages = _ConcurrentEmitList(subscription.pending_messages)

        def _emit_during_clear() -> None:
            start_emit.wait(1.0)
            bridge.event.emit("plugin.toast", {"index": 1})
            emitted.set()

        worker_context = copy_context()
        worker = Thread(target=worker_context.run, args=(_emit_during_clear,))
        worker.start()
        first_messages = flush_event_messages(session=session)
        worker.join(1.0)
        assert emitted.is_set()
        second_messages = flush_event_messages(session=session)
    finally:
        context.unregister()

    assert [cast(dict[str, JSONValue], message.payload)["payload"] for message in first_messages] == [{"index": 0}]
    assert [cast(dict[str, JSONValue], message.payload)["payload"] for message in second_messages] == [{"index": 1}]


def test_webui_client_dispose_clears_event_subscriptions() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_client_dispose",
            client_key="client.webui_event_client_dispose",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    bridge = create_webui_bridge(context)
    _subscribe_event(
        pump,
        session,
        request_id="request-event-client-dispose-subscribe",
        name="plugin.toast",
    )

    assert (
        event_subscription_count(
            plugin_id=session.plugin_id,
            client_key=session.client_key,
            name="plugin.toast",
        )
        == 1
    )
    bridge.dispose()

    assert (
        event_subscription_count(
            plugin_id=session.plugin_id,
            client_key=session.client_key,
            name="plugin.toast",
        )
        == 0
    )
    context.unregister()


def test_webui_event_subscribe_rejects_non_local_page() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_remote",
            client_key="client.webui_event_remote",
            source=WebSourceInfo(kind=WebSourceKind.REMOTE_URL, value="https://example.test/index.html"),
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id="request-event-remote",
                        method="event.subscribe",
                        name="plugin.toast",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert response["ok"] is False
    assert response["channel"] == "event"
    assert error["code"] == WebUIErrorCode.ORIGIN_NOT_ALLOWED.value


def test_webui_event_subscribe_rejects_stale_document() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_stale",
            client_key="client.webui_event_stale",
        )
    )
    request = _event_request(
        session=session,
        request_id="request-event-stale",
        method="event.subscribe",
        name="plugin.toast",
    )
    request["documentId"] = "document.stale"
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

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert response["ok"] is False
    assert response["channel"] == "event"
    assert error["code"] == WebUIErrorCode.SESSION_CLOSED.value


def test_webui_event_unsubscribe_rejects_unknown_subscription_id() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_unknown_unsubscribe",
            client_key="client.webui_event_unknown_unsubscribe",
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id="request-event-unknown-unsubscribe",
                        method="event.unsubscribe",
                        subscription_id="evt_missing",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert response["ok"] is False
    assert response["channel"] == "event"
    assert response["method"] == "event.unsubscribe"
    assert error["code"] == WebUIErrorCode.SUBSCRIPTION_NOT_FOUND.value


def test_webui_event_subscription_limit_is_bounded_per_document() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_limit",
            client_key="client.webui_event_limit",
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())

    for index in range(MAX_EVENT_SUBSCRIPTIONS_PER_DOCUMENT):
        _subscribe_event(
            pump,
            session,
            request_id=f"request-event-limit-{index}",
            name=f"plugin.topic_{index}",
        )
        discard_webui_request_budgets(
            plugin_id=session.plugin_id,
            client_key=session.client_key,
            session_id=session.session_id,
            document_id=session.document_id,
        )
    overflow_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id="request-event-limit-overflow",
                        method="event.subscribe",
                        name="plugin.too_many",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, overflow_helper) == 1
    response = _decode_last_webui_response(overflow_helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert response["ok"] is False
    assert error["code"] == WebUIErrorCode.RATE_LIMITED.value
    assert event_subscription_count(plugin_id=session.plugin_id, client_key=session.client_key) == (
        MAX_EVENT_SUBSCRIPTIONS_PER_DOCUMENT
    )


def test_webui_action_emitted_event_is_sent_before_action_response() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_event_order",
            client_key="client.webui_event_order",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    try:
        bridge = create_webui_bridge(context)
        _subscribe_event(
            pump,
            session,
            request_id="request-event-order-subscribe",
            name="plugin.toast",
        )

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload, action_context
            bridge.event.emit("plugin.toast", {"phase": "during-action"})
            return {"done": True}

        bridge.action("plugin.do_work", handler)
        action_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=1,
                    kind="ordered",
                    payload=encode_base64_json(
                        _action_request(
                            session=session,
                            request_id="request-event-order-action",
                            name="plugin.do_work",
                            payload={},
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        assert pump.pump_session(session, action_helper) == 1
        host_messages = _decode_host_message_batch(action_helper.sent_page_data[0][1])
        response = _decode_webui_response_data(action_helper.sent_page_data[1][1])
    finally:
        context.unregister()

    assert len(action_helper.sent_page_data) == 2
    assert host_messages[0]["channel"] == "event"
    assert host_messages[0]["kind"] == "event.emit"
    payload = cast(dict[str, JSONValue], host_messages[0]["payload"])
    assert payload["payload"] == {"phase": "during-action"}
    assert response["ok"] is True
    assert response["method"] == "action.call"


def test_page_events_are_not_consumed_before_creation_ack() -> None:
    class CountingHelper(_FakeWebUIHelper):
        def __init__(self) -> None:
            super().__init__(())
            self.reads = 0

        @override
        def read_webui_events(self, surface_id: str) -> tuple[WebUIHelperEvent, ...]:
            self.reads += 1
            return super().read_webui_events(surface_id)

    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(plugin_id="plugin.pending", client_key="client.pending")
    )
    store.mark_surface_create_requested(session.session_id, "waiting")
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    helper = CountingHelper()
    assert pump.pump_session(session, helper) == 0
    assert helper.reads == 0 and helper.sent_page_data == []
    store.mark_surface_created(session.session_id, "created")
    assert pump.pump_session(session, helper) == 0
    assert helper.reads == 1
