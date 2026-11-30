"""Resource IO completion ordering and retry behavior at the WebUI pump boundary."""

from __future__ import annotations

from pytest import MonkeyPatch
from typing_extensions import override

from nexus_web.cef.page_data import PageDataMessage, PageDataTarget, PageDataWrite
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.host.resource_io import wire as wire_module
from nexus_web.host.resource_io.operations import ResourceOperationBinding, ResourceOperationRegistry
from nexus_web.host.session_port import BlenderWebSessionHostPort
from nexus_web.runtime.session.webui import event_pump as pump_module
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.session.webui.request_dispatch import WebUIDispatchResult
from nexus_web.runtime.webui.event_dispatch import WEBUI_RESOURCE_COMPLETED_EVENT, clear_session_events
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.protocol import success_response
from nexus_web.runtime.webui.protocol_base import encode_base64_json
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _FakeWebUIHelper,
    _subscribe_event,
    _webui_session_request,
)


class _OrderedHelper(_FakeWebUIHelper):
    def __init__(self, events: tuple[WebUIHelperEvent, ...]) -> None:
        super().__init__(events)
        self.write_order: list[str] = []

    @override
    def send_page_data(
        self, surface_id: str, *, target: PageDataTarget, messages: tuple[PageDataMessage, ...]
    ) -> PageDataWrite:
        self.write_order.append("response" if messages[0].route == "response" else "completion")
        return super().send_page_data(surface_id, target=target, messages=messages)


class _ResponseFailingHelper(_FakeWebUIHelper):
    @override
    def send_page_data(
        self, surface_id: str, *, target: PageDataTarget, messages: tuple[PageDataMessage, ...]
    ) -> PageDataWrite:
        self.sent_page_data.append((surface_id, messages))
        return "write_failed"


def test_host_message_failure_stops_the_response_and_cleans_operations(monkeypatch: MonkeyPatch) -> None:
    from nexus_web.runtime.webui.host_message import HostMessage

    store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)
    operation_id = _queue_commit_result(registry, session)
    document_id = session.document_id
    assert document_id is not None

    def dispatch_request(**_kwargs: object) -> WebUIDispatchResult:
        return WebUIDispatchResult(
            success_response(
                request_id="request-commit",
                session_id=session.session_id,
                document_id=document_id,
                channel="resource",
                method="resource.commitSaveResource",
                result={},
            ),
            host_messages=(HostMessage("state", "snapshot", session.session_id, document_id, {}),),
        )

    monkeypatch.setattr(pump_module, "dispatch_webui_parsed_request", dispatch_request)
    helper = _ResponseFailingHelper((_commit_request_event(session),))
    pump.pump_session(session, helper)
    current = store.get_session(session.session_id)
    assert current is not None and current.status is WebSessionStatus.ERROR
    assert len(helper.sent_page_data) == 1
    assert helper.retryable_page_data == []
    assert registry.describe_operation(operation_id) is None


def test_commit_start_response_is_written_before_queued_completion(monkeypatch: MonkeyPatch) -> None:
    _store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)
    operation_ids: list[str] = []

    def dispatch_request(**_kwargs: object) -> WebUIDispatchResult:
        operation_id = _queue_commit_result(registry, session)
        operation_ids.append(operation_id)
        document_id = session.document_id
        assert document_id is not None
        return WebUIDispatchResult(
            success_response(
                request_id="request-commit",
                session_id=session.session_id,
                document_id=document_id,
                channel="resource",
                method="resource.commitSaveResource",
                result={"operationId": operation_id},
            )
        )

    monkeypatch.setattr(pump_module, "dispatch_webui_parsed_request", dispatch_request)
    helper = _OrderedHelper((_commit_request_event(session),))

    try:
        assert pump.pump_session(session, helper) == 2
    finally:
        clear_session_events(session=session)

    assert helper.write_order == ["response", "completion"]
    assert len(operation_ids) == 1
    assert registry.describe_operation(operation_ids[0]) is None


def test_start_response_write_failure_prevents_completion(monkeypatch: MonkeyPatch) -> None:
    store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)
    operation_ids: list[str] = []

    def dispatch_request(**_kwargs: object) -> WebUIDispatchResult:
        operation_id = _queue_commit_result(registry, session)
        operation_ids.append(operation_id)
        document_id = session.document_id
        assert document_id is not None
        return WebUIDispatchResult(
            success_response(
                request_id="request-commit-failed-response",
                session_id=session.session_id,
                document_id=document_id,
                channel="resource",
                method="resource.commitSaveResource",
                result={"operationId": operation_id},
            )
        )

    monkeypatch.setattr(pump_module, "dispatch_webui_parsed_request", dispatch_request)
    helper = _ResponseFailingHelper((_commit_request_event(session),))

    pump.pump_session(session, helper)

    current = store.get_session(session.session_id)
    assert current is not None
    assert current.status == WebSessionStatus.ERROR
    assert helper.retryable_page_data == []
    assert len(operation_ids) == 1
    assert registry.describe_operation(operation_ids[0]) is None


def test_response_failure_stops_later_events_in_the_same_pump(monkeypatch: MonkeyPatch) -> None:
    store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)

    def dispatch_request(**_kwargs: object) -> WebUIDispatchResult:
        operation_id = _queue_commit_result(registry, session)
        document_id = session.document_id
        assert document_id is not None
        return WebUIDispatchResult(
            success_response(
                request_id="request-terminal-boundary",
                session_id=session.session_id,
                document_id=document_id,
                channel="resource",
                method="resource.commitSaveResource",
                result={"operationId": operation_id},
            )
        )

    monkeypatch.setattr(pump_module, "dispatch_webui_parsed_request", dispatch_request)
    helper = _ResponseFailingHelper(
        (
            _commit_request_event(session),
            WebUIHelperEvent(
                sequence=2,
                kind="browser_state",
                payload=encode_base64_json(
                    {
                        "url": "file:///tmp/reloaded.html",
                        "title": "",
                        "canGoBack": False,
                        "canGoForward": False,
                        "loading": False,
                    }
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, helper) == 1

    current = store.get_session(session.session_id)
    assert current is not None
    assert current.status == WebSessionStatus.ERROR
    assert current.document_id is None
    assert current.current_url == session.current_url
    assert len(helper.sent_page_data) == 1  # Failed transport cleanup sends no further page messages.


def test_completion_write_retries_once_per_pump_without_early_helper_failure(monkeypatch: MonkeyPatch) -> None:
    _store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)
    operation_id = _queue_commit_result(registry, session)
    helper = _FakeWebUIHelper((), retryable_results=("write_failed", "write_failed", "accepted"))

    try:
        assert pump.pump_session(session, helper) == 0
        first = registry.describe_operation(operation_id)
        assert first is not None and first.delivery_attempts == 1
        assert helper.control_channel_failures == []

        assert pump.pump_session(session, helper) == 0
        second = registry.describe_operation(operation_id)
        assert second is not None and second.delivery_attempts == 2
        assert helper.control_channel_failures == []

        assert pump.pump_session(session, helper) == 1
    finally:
        clear_session_events(session=session)

    assert len(helper.retryable_page_data) == 3
    assert registry.describe_operation(operation_id) is None
    assert helper.control_channel_failures == []


def test_third_completion_write_failure_stops_helper_and_fails_session(monkeypatch: MonkeyPatch) -> None:
    store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)
    operation_id = _queue_commit_result(registry, session)
    helper = _FakeWebUIHelper((), retryable_results=("write_failed", "write_failed", "write_failed"))

    assert pump.pump_session(session, helper) == 0
    assert pump.pump_session(session, helper) == 0
    assert pump.pump_session(session, helper) == 0

    current = store.get_session(session.session_id)
    assert current is not None
    assert current.status == WebSessionStatus.ERROR
    assert len(helper.retryable_page_data) == 3
    assert len(helper.control_channel_failures) == 1
    assert registry.describe_operation(operation_id) is None


def test_completion_backpressure_keeps_ownership_without_failure_attempts(monkeypatch: MonkeyPatch) -> None:
    _store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)
    operation_id = _queue_commit_result(registry, session)
    helper = _FakeWebUIHelper((), retryable_results=("would_block",) * 4 + ("accepted",))
    try:
        for _ in range(4):
            assert pump.pump_session(session, helper) == 0
            operation = registry.describe_operation(operation_id)
            assert operation is not None and operation.delivery_attempts == 0
        assert pump.pump_session(session, helper) == 1
        assert pump.pump_session(session, helper) == 0
        assert registry.describe_operation(operation_id) is None
        assert len(helper.retryable_page_data) == 5
        assert helper.control_channel_failures == []
    finally:
        clear_session_events(session=session)


def test_fatal_completion_failure_stops_the_same_pump_tick(monkeypatch: MonkeyPatch) -> None:
    store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=True)
    first_operation_id = _queue_commit_result(registry, session)
    second_operation_id = _queue_commit_result(registry, session)
    helper = _FakeWebUIHelper((), retryable_results=("write_failed",) * 6)

    assert pump.pump_session(session, helper) == 0
    assert pump.pump_session(session, helper) == 0
    assert pump.pump_session(session, helper) == 0

    current = store.get_session(session.session_id)
    assert current is not None
    assert current.status == WebSessionStatus.ERROR
    assert len(helper.retryable_page_data) == 5
    assert len(helper.control_channel_failures) == 1
    assert registry.describe_operation(first_operation_id) is None
    assert registry.describe_operation(second_operation_id) is None


def test_missing_completion_subscription_fails_without_consuming_write_attempt(monkeypatch: MonkeyPatch) -> None:
    store, session, pump, registry = _completion_fixture(monkeypatch, subscribe=False)
    operation_id = _queue_commit_result(registry, session)
    helper = _FakeWebUIHelper(())

    assert pump.pump_session(session, helper) == 0

    current = store.get_session(session.session_id)
    assert current is not None
    assert current.status == WebSessionStatus.ERROR
    assert helper.retryable_page_data == []
    assert helper.control_channel_failures == []
    assert registry.describe_operation(operation_id) is None


def _completion_fixture(
    monkeypatch: MonkeyPatch,
    *,
    subscribe: bool,
) -> tuple[WebSessionStore, WebSessionInfo, WebUIEventPump, ResourceOperationRegistry]:
    registry = ResourceOperationRegistry()
    monkeypatch.setattr(wire_module, "get_resource_operation_registry", lambda: registry)
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(plugin_id="plugin.resource_completion", client_key="client.resource_completion")
    )
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    if subscribe:
        _subscribe_event(
            pump,
            session,
            request_id="request-completion-subscribe",
            name=WEBUI_RESOURCE_COMPLETED_EVENT,
        )
    return store, session, pump, registry


def _queue_commit_result(registry: ResourceOperationRegistry, session: WebSessionInfo) -> str:
    binding = ResourceOperationBinding.from_session(session)
    started = registry.start_operation(binding=binding, kind="commit_save", modal=False, backend_pending=True)
    assert started.operation_id is not None
    assert registry.record_async_page_result(
        operation_id=started.operation_id,
        binding=binding,
        result={"ok": True},
    )
    return started.operation_id


def _commit_request_event(session: WebSessionInfo) -> WebUIHelperEvent:
    document_id = session.document_id
    assert document_id is not None
    return WebUIHelperEvent(
        sequence=1,
        kind="ordered",
        payload=encode_base64_json(
            {
                "protocolVersion": 1,
                "messageType": "request",
                "channel": "resource",
                "method": "resource.commitSaveResource",
                "requestId": "request-commit",
                "sessionId": session.session_id,
                "documentId": document_id,
                "payload": {"destinationId": "dest.test", "resourceId": "resource.test"},
            }
        ),
        surface_id=session.surface_id,
    )
