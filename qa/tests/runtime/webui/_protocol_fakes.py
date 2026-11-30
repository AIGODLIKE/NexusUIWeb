from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from pathlib import Path
from typing import Literal, cast

from typing_extensions import override

from nexus_web import web
from nexus_web.cef.page_data import PageDataMessage, PageDataStatus, PageDataTarget, PageDataWrite
from nexus_web.client_context import WebClientContext, create_client_context
from nexus_web.contracts.availability import (
    WebHelperProcessInfo,
    WebHelperStatus,
)
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.host import get_web_window_registry, plan_web_window_session
from nexus_web.public import WebStateContext, WebStateQuery, WebStateShape
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime.session.state.store import WebSessionStore as RuntimeWebSessionStore
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.event_dispatch import WEBUI_RESOURCE_COMPLETED_EVENT
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    decode_base64_json,
    encode_base64_json,
)
from nexus_web.runtime.webui.state.registry import StateProviderSchema
from qa.tests._webui_tokens import (
    NEXUS_WEB_STATE_PLUGIN_READ,
)
from qa.tests.runtime._webui_fixtures import (
    _decode_host_message_batch,
    _decode_last_webui_response,
    _decode_webui_response_data,
)


class WebSessionStore(RuntimeWebSessionStore):
    """Test store with one renderer context already established."""

    @override
    def create_waiting_session(
        self,
        request: WebSessionRequest,
        *,
        unavailable_slot_ids: Collection[int] = (),
    ) -> WebSessionInfo:
        session = super().create_waiting_session(
            request,
            unavailable_slot_ids=unavailable_slot_ids,
        )
        self.remember_page_generation(session.session_id, helper_epoch=1, page_generation=1)
        return self.activate_context(
            session.session_id,
            document_id=f"doc_test_{session.session_id}",
            context_token=f"ctx_test_{session.session_id}",
            url=request.source.value,
            trusted=True,
            helper_epoch=1,
        )


def _context_event(
    *,
    session: WebSessionInfo,
    sequence: int,
    kind: Literal["context_created", "context_released"],
    document_id: str,
    context_token: str,
    url: str,
    trusted: bool,
    helper_epoch: int = 1,
) -> WebUIHelperEvent:
    return WebUIHelperEvent(
        sequence=sequence,
        kind=kind,
        payload=encode_base64_json(
            {
                "browserId": 1,
                "contextToken": context_token,
                "documentId": document_id,
                "frameId": "1",
                "runtimeProtocol": CURRENT_WEB_PROTOCOL,
                "pageGeneration": 1,
                "sessionId": session.session_id,
                "trusted": trusted,
                "url": url,
            }
        ),
        surface_id=session.surface_id,
        helper_epoch=helper_epoch,
    )


def _action_request(
    *,
    session: WebSessionInfo,
    request_id: str,
    name: str,
    payload: JSONValue,
) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    return {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "action",
        "method": "action.call",
        "requestId": request_id,
        "sessionId": session.session_id,
        "documentId": document_id,
        "name": name,
        "payload": payload,
    }


def _state_request(
    *,
    session: WebSessionInfo,
    request_id: str,
    method: str,
    key: str | None = None,
    query: JSONValue = None,
) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    request: dict[str, JSONValue] = {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "state",
        "method": method,
        "requestId": request_id,
        "sessionId": session.session_id,
        "documentId": document_id,
    }
    if key is not None:
        request["key"] = key
    if query is not None:
        request["query"] = query
    return request


def _event_request(
    *,
    session: WebSessionInfo,
    request_id: str,
    method: str,
    name: str | None = None,
    subscription_id: str | None = None,
) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    request: dict[str, JSONValue] = {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "event",
        "method": method,
        "requestId": request_id,
        "sessionId": session.session_id,
        "documentId": document_id,
    }
    if name is not None:
        request["name"] = name
    if subscription_id is not None:
        request["subscriptionId"] = subscription_id
    return request


def _ready_request(*, session: WebSessionInfo, request_id: str) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    return {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "lifecycle",
        "method": "lifecycle.ready",
        "requestId": request_id,
        "sessionId": session.session_id,
        "documentId": document_id,
    }


def _animation_request(
    *,
    session: WebSessionInfo,
    request_id: str,
    ttl_ms: float,
    fps: float,
) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    return {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "animation",
        "method": "animation.redrawLease",
        "requestId": request_id,
        "sessionId": session.session_id,
        "documentId": document_id,
        "ttlMs": ttl_ms,
        "fps": fps,
    }


def _window_request(
    *,
    session: WebSessionInfo,
    request_id: str,
    reason: str | None = None,
) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    payload: dict[str, JSONValue] = {}
    if reason is not None:
        payload["reason"] = reason
    return {
        "protocolVersion": 1,
        "messageType": "request",
        "channel": "window",
        "method": "window.close",
        "requestId": request_id,
        "sessionId": session.session_id,
        "documentId": document_id,
        "payload": payload,
    }


def _webui_session_request(
    *,
    plugin_id: str,
    client_key: str,
    source: WebSourceInfo | None = None,
    window_key: str | None = None,
) -> WebSessionRequest:
    return WebSessionRequest(
        plugin_id=plugin_id,
        client_key=client_key,
        source=source or WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        window_key=window_key,
    )


def _create_registered_window_session(
    store: WebSessionStore,
    tmp_path: Path,
    *,
    plugin_id: str,
    client_key: str,
    window_key: str,
) -> WebSessionInfo:
    page = f"{window_key}.html"
    page_path = tmp_path / page
    page_path.write_text("<html></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id=plugin_id,
        client_key=client_key,
        window_key=window_key,
        spec=web.window(web.local_app(page), size=web.window_size((100, 80))),
        default_root=tmp_path,
    )
    registry = get_web_window_registry()
    registry.register(plan.record)
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id=plugin_id,
            client_key=client_key,
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value=page_path.as_uri()),
            window_key=window_key,
        )
    )
    registry.bind_session(
        plugin_id=plugin_id,
        window_key=window_key,
        session_id=session.session_id,
        surface_id=session.surface_id,
    )
    return session


def _register_demo_state(session: WebSessionInfo, *, shape: WebStateShape = "item") -> WebClientContext:
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(context)

    def handler(query: WebStateQuery, state_context: WebStateContext) -> JSONValue:
        del state_context
        item: dict[str, JSONValue] = {
            "id": "plugin.demo",
            "type": "mock",
            "status": "ready",
            "secret": "hidden",
        }
        if shape == "list":
            limit = query.limit or 3
            return {
                "items": [
                    {
                        "id": f"task-{index}",
                        "type": "task",
                        "status": "ready",
                        "secret": "hidden",
                    }
                    for index in range(limit)
                ]
            }
        return {"item": item}

    bridge.state(
        "plugin.demo",
        handler,
        schema=StateProviderSchema(
            shape=shape,
            fields={
                "id": {"type": "string"},
                "type": {"type": "string"},
                "status": {"type": "string"},
                "secret": {"type": "string", "sensitivity": "user_content"},
            },
            default_fields=("id", "type", "status"),
            filterable=("status",),
            sortable=("id", "status"),
            default_limit=3 if shape == "list" else None,
            max_limit=10 if shape == "list" else None,
            permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
        ),
    )
    return context


def _subscribe_state(pump: WebUIEventPump, session: WebSessionInfo, *, request_id: str) -> str:
    return _subscribe_state_key(pump, session, request_id=request_id, key="plugin.demo")


def _subscribe_state_key(
    pump: WebUIEventPump,
    session: WebSessionInfo,
    *,
    request_id: str,
    key: str,
) -> str:
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _state_request(
                        session=session,
                        request_id=request_id,
                        method="state.subscribe",
                        key=key,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    result = cast(dict[str, JSONValue], response["result"])
    subscription_id = result["subscriptionId"]
    assert isinstance(subscription_id, str)
    return subscription_id


def _subscribe_event(
    pump: WebUIEventPump,
    session: WebSessionInfo,
    *,
    request_id: str,
    name: str,
) -> str:
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id=request_id,
                        method="event.subscribe",
                        name=name,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    result = cast(dict[str, JSONValue], response["result"])
    subscription_id = result["subscriptionId"]
    assert isinstance(subscription_id, str)
    return subscription_id


def _unsubscribe_event(
    pump: WebUIEventPump,
    session: WebSessionInfo,
    *,
    request_id: str,
    subscription_id: str,
) -> dict[str, JSONValue]:
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id=request_id,
                        method="event.unsubscribe",
                        subscription_id=subscription_id,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    result = response["result"]
    assert isinstance(result, dict)
    return result


def _unsubscribe_state(
    pump: WebUIEventPump,
    session: WebSessionInfo,
    *,
    request_id: str,
    subscription_id: str,
) -> dict[str, JSONValue]:
    document_id = session.document_id
    assert isinstance(document_id, str)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    {
                        "protocolVersion": 1,
                        "messageType": "request",
                        "channel": "state",
                        "method": "state.unsubscribe",
                        "requestId": request_id,
                        "sessionId": session.session_id,
                        "documentId": document_id,
                        "subscriptionId": subscription_id,
                    }
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    result = response["result"]
    assert isinstance(result, dict)
    return result


def _decode_last_action_response(helper: _FakeWebUIHelper) -> dict[str, JSONValue]:
    return _decode_last_webui_response(helper)


class _FakeWebUIHelper:
    def __init__(
        self,
        events: tuple[WebUIHelperEvent, ...],
        *,
        retryable_results: tuple[Literal["accepted", "would_block", "write_failed"], ...] = (),
    ) -> None:
        self._events = events
        self.delivery_status: PageDataStatus = "dispatched"
        self._retryable_results = list(retryable_results)
        self.sent_page_data: list[tuple[str, tuple[PageDataMessage, ...]]] = []
        self.retryable_page_data: list[tuple[str, tuple[PageDataMessage, ...]]] = []
        self.control_channel_failures: list[str] = []

    def page_data_checkpoint(self, surface: str, target: PageDataTarget) -> int:
        return len(self.sent_page_data)

    def page_data_status(self, surface: str, target: PageDataTarget, end: int = 0) -> PageDataStatus:
        return self.delivery_status

    def read_webui_events(self, surface_id: str) -> tuple[WebUIHelperEvent, ...]:
        events: list[WebUIHelperEvent] = []
        for event in self._events:
            if event.surface_id != surface_id:
                continue
            if event.kind in {"latest", "ordered", "text_focus"}:
                event = replace(
                    event,
                    helper_epoch=event.helper_epoch if event.helper_epoch is not None else 1,
                    context_token=event.context_token or f"ctx_test_{surface_id}",
                    coalesce_key=event.coalesce_key or "test-operation",
                )
            events.append(event)
        return tuple(events)

    def send_page_data(
        self, surface_id: str, *, target: PageDataTarget, messages: tuple[PageDataMessage, ...]
    ) -> PageDataWrite:
        assert target.context_token and target.page_generation > 0 and target.helper_epoch > 0
        self.sent_page_data.append((surface_id, messages))
        completion = False
        for item in messages:
            if item.route != "host":
                continue
            envelope = decode_base64_json(item.payload)
            payload = envelope.get("payload") if isinstance(envelope, dict) else None
            if isinstance(payload, dict) and payload.get("name") == WEBUI_RESOURCE_COMPLETED_EVENT:
                completion = True
        if not completion:
            return "accepted"
        self.retryable_page_data.append((surface_id, messages))
        if self._retryable_results:
            return self._retryable_results.pop(0)
        return "accepted"

    def mark_control_channel_failed(self, message: str) -> WebHelperProcessInfo:
        self.control_channel_failures.append(message)
        return WebHelperProcessInfo(
            status=WebHelperStatus.START_FAILED,
            pid=None,
            executable=None,
            working_dir=None,
            data_root=None,
            started_at_monotonic=None,
            last_exit_code=None,
            restart_count=0,
            message=message,
        )


__all__ = (
    "_FakeWebUIHelper",
    "_action_request",
    "_animation_request",
    "_create_registered_window_session",
    "_context_event",
    "_decode_host_message_batch",
    "_decode_last_action_response",
    "_decode_last_webui_response",
    "_decode_webui_response_data",
    "_event_request",
    "_ready_request",
    "_register_demo_state",
    "_state_request",
    "_subscribe_event",
    "_subscribe_state",
    "_subscribe_state_key",
    "_unsubscribe_event",
    "_unsubscribe_state",
    "_webui_session_request",
    "_window_request",
    "WebSessionStore",
)
