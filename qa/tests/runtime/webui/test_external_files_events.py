from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from nexus_web.cef.page_data import PageDataMessage, PageDataTarget, PageDataWrite
from nexus_web.contracts.session import WebSessionInfo
from nexus_web.host.resource_io import wire as resource_io_wire
from nexus_web.host.resource_io.buffer import ImportBufferRegistry, get_import_buffer_registry
from nexus_web.host.resource_io.operations import ResourceOperationBinding, ResourceOperationRegistry
from nexus_web.host.resource_io.tickets import DestinationTicketRegistry
from nexus_web.host.session_port import BlenderWebSessionHostPort
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui.event_dispatch import (
    WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
    clear_session_events,
    emit_webui_event,
    emit_webui_event_to_session,
    flush_event_messages,
)
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.protocol_base import JSONValue, WebUIErrorCode, WebUIProtocolError, encode_base64_json
from nexus_web.runtime.webui.resource.import_lease import ImportLeaseRegistry
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger, binding_from_session
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _decode_host_message_batch,
    _event_request,
    _FakeWebUIHelper,
    _webui_session_request,
)


def test_external_files_event_subscribe_accepts_framework_event_with_declaration_token() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.external_files_event",
            client_key="client.external_files_event",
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
                        request_id="request-external-files-subscribe",
                        method="event.subscribe",
                        name=WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        assert (
            WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).pump_session(session, helper)
            == 1
        )
        result = cast(dict[str, JSONValue], _decode_external_response(helper)["result"])
    finally:
        clear_session_events(session=session)

    assert result["name"] == WEBUI_EXTERNAL_FILES_IMPORT_EVENT
    assert isinstance(result["subscriptionId"], str)


def test_external_files_event_subscribe_accepts_trusted_local_document() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.external_files_trusted_local", client_key="client.external_files_trusted_local"
        )
    )
    response = _subscribe_external_files_event(store, session)

    assert response["ok"] is True
    result = cast(dict[str, JSONValue], response["result"])
    assert result["name"] == WEBUI_EXTERNAL_FILES_IMPORT_EVENT


def test_plugin_event_emit_cannot_use_reserved_external_files_event_name() -> None:
    with pytest.raises(WebUIProtocolError) as error:
        emit_webui_event(
            plugin_id="plugin.external_files_reserved",
            client_key="client.external_files_reserved",
            name=WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
            payload={},
        )

    assert error.value.code is WebUIErrorCode.INVALID_PARAMS


def test_framework_external_files_event_targets_current_session_only() -> None:
    store = WebSessionStore()
    target = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.external_files_target",
            client_key="client.external_files_target",
        )
    )
    other = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.external_files_other",
            client_key="client.external_files_other",
        )
    )
    try:
        target_response = _subscribe_external_files_event(store, target)
        other_response = _subscribe_external_files_event(store, other)
        assert target_response["ok"] is True
        assert other_response["ok"] is True

        delivered = emit_webui_event_to_session(
            session=target,
            name=WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
            payload={"source": "drop", "files": []},
        )
        target_messages = flush_event_messages(session=target)
        other_messages = flush_event_messages(session=other)
    finally:
        clear_session_events(session=target)
        clear_session_events(session=other)

    assert delivered == 1
    assert len(target_messages) == 1
    assert other_messages == ()
    payload = cast(dict[str, JSONValue], target_messages[0].payload)
    assert payload["name"] == WEBUI_EXTERNAL_FILES_IMPORT_EVENT
    assert payload["payload"] == {"source": "drop", "files": []}


@pytest.mark.parametrize("response_accepted", (True, False))
def test_subscribing_to_external_files_event_flushes_buffered_import(
    monkeypatch: pytest.MonkeyPatch, response_accepted: bool
) -> None:
    """Regression: a subscribe arriving after a buffered drop must still
    deliver it -- closing the loop between buffer.py and event.subscribe.

    Before the fix, nothing ever called flush_imports on subscribe, so an
    import buffered while nobody was listening stayed buffered forever (or
    until its 30s TTL silently expired).
    """

    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.external_files_buffer_flush",
            client_key="client.external_files_buffer_flush",
        )
    )
    buffer_registry = get_import_buffer_registry()
    binding = ResourceOperationBinding.from_session(session)
    buffered_payload: dict[str, JSONValue] = {
        "importId": "import_buffered",
        "source": "drop",
        "clientPoint": None,
        "files": [],
        "rejected": [],
    }
    buffer_registry.buffer_import(binding=binding, payload=buffered_payload)
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id="request-flush-on-subscribe",
                        method="event.subscribe",
                        name=WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    host_port = BlenderWebSessionHostPort()
    flush_imports = host_port.flush_buffered_external_files

    def flush_after_response(*, session: WebSessionInfo) -> int:
        assert response_accepted, "Imports must not flush when the subscription response cannot be sent."
        return flush_imports(session=session)

    monkeypatch.setattr(host_port, "flush_buffered_external_files", flush_after_response)
    rejected_messages: list[PageDataMessage] = []
    if not response_accepted:

        def reject_response(
            surface_id: str, *, target: PageDataTarget, messages: tuple[PageDataMessage, ...]
        ) -> PageDataWrite:
            del surface_id, target
            rejected_messages.extend(messages)
            return "write_failed"

        monkeypatch.setattr(helper, "send_page_data", reject_response)

    try:
        WebUIEventPump(session_store=store, host_port=host_port).pump_session(session, helper)
        # The flush must be idempotent: nothing should be left buffered once
        # the one subscribe above has already flushed it.
        remaining = buffer_registry.flush_imports(binding=binding)
    finally:
        clear_session_events(session=session)

    if not response_accepted:
        assert [message.route for message in rejected_messages] == ["response"]
        failed_session = store.get_session(session.session_id)
        assert failed_session is not None and failed_session.status.value == "error"
        return
    assert remaining == ()
    routes = [message.route for _, batch in helper.sent_page_data for message in batch]
    assert routes.index("response") < routes.index("host")
    host_message_script = next(
        script for _, script in helper.sent_page_data if any(item.route == "host" for item in script)
    )
    import_messages = [
        message
        for message in _decode_host_message_batch(host_message_script)
        if isinstance(message.get("payload"), dict)
        and cast(dict[str, JSONValue], message["payload"]).get("name") == WEBUI_EXTERNAL_FILES_IMPORT_EVENT
    ]
    assert len(import_messages) == 1
    delivered_payload = cast(dict[str, JSONValue], import_messages[0]["payload"])["payload"]
    assert delivered_payload == buffered_payload


def test_session_close_discards_resource_io_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: closing a session must release its pending resource_io
    state too -- the operation modal lock, destination tickets, import
    leases, and buffered imports. Before the fix, this cleanup point only
    ever discarded the resource ledger itself, leaking everything the
    resource_io/import-lease registries own for the closed session.
    """

    operations = ResourceOperationRegistry()
    tickets = DestinationTicketRegistry()
    buffer_registry = ImportBufferRegistry()
    ledger = WebResourceLedger(cache_root=tmp_path / "ledger", store={})
    lease_registry = ImportLeaseRegistry(ledger=ledger)
    monkeypatch.setattr(resource_io_wire, "get_resource_operation_registry", lambda: operations)
    monkeypatch.setattr(resource_io_wire, "get_destination_ticket_registry", lambda: tickets)
    monkeypatch.setattr(resource_io_wire, "get_import_buffer_registry", lambda: buffer_registry)
    monkeypatch.setattr(resource_io_wire, "get_import_lease_registry", lambda: lease_registry)

    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.external_files_session_close",
            client_key="client.external_files_session_close",
        )
    )
    operation_binding = ResourceOperationBinding.from_session(session)
    start = operations.start_operation(binding=operation_binding, kind="pick_files", modal=True)
    assert start.operation_id is not None
    assert operations.active_modal_operation() == start.operation_id
    destination_id = tickets.issue_destination(
        binding=operation_binding,
        kind="file",
        real_path=tmp_path / "chosen.png",
        operation_id=start.operation_id,
    )
    buffer_registry.buffer_import(
        binding=operation_binding,
        payload={"importId": "import_leaked", "source": "drop", "clientPoint": None, "files": [], "rejected": []},
    )
    resource_binding = binding_from_session(session)
    ledger.register_bytes(
        binding=resource_binding, resource_id="external.leaked", kind="binary", mime="image/png", data=b"x"
    )
    lease_registry.register_import_lease(
        binding=resource_binding, import_id="import_leaked", items=(("item_leaked", "external.leaked"),)
    )

    try:
        WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).clear_session(session)

        snapshot = operations.describe_operation(start.operation_id)
        assert snapshot is not None
        assert snapshot.state == "stale"
        assert snapshot.backend_pending
        assert operations.active_modal_operation() == start.operation_id
        assert tickets.resolve_destination(destination_id=destination_id, binding=operation_binding) is None
        assert buffer_registry.flush_imports(binding=operation_binding) == ()
        assert lease_registry.describe(item_id="item_leaked") is None

        assert operations.record_backend_result(
            operation_id=start.operation_id,
            result={"status": "cancelled", "paths": []},
        )
        assert operations.active_modal_operation() is None
        assert operations.describe_operation(start.operation_id) is None
    finally:
        clear_session_events(session=session)


def _subscribe_external_files_event(store: WebSessionStore, session: WebSessionInfo) -> dict[str, JSONValue]:
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _event_request(
                        session=session,
                        request_id=f"request-external-files-{id(session)}",
                        method="event.subscribe",
                        name=WEBUI_EXTERNAL_FILES_IMPORT_EVENT,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).pump_session(session, helper)
    return _decode_external_response(helper)


def _decode_external_response(helper: _FakeWebUIHelper) -> dict[str, JSONValue]:
    from qa.tests.runtime.webui._protocol_fakes import _decode_last_webui_response

    response: dict[str, JSONValue] = _decode_last_webui_response(helper)
    return response
