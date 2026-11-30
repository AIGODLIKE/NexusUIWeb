from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from typing_extensions import override

from nexus_web.cef.page_data import PageDataMessage, PageDataTarget, PageDataWrite
from nexus_web.client_context import create_client_context
from nexus_web.contracts.session import WebSessionRequest
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.host import clear_web_window_records, get_web_window_registry
from nexus_web.host import draw_loop as host_draw_loop
from nexus_web.host.resource_io import wire as resource_io_wire
from nexus_web.host.resource_io.operations import ResourceOperationBinding, ResourceOperationRegistry
from nexus_web.host.session_port import BlenderWebSessionHostPort
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.session.webui.window import CloseCurrentWindowCommand, PendingWindowClose
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.budget import RATE_LIMIT_PER_WINDOW
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.host_message import (
    HostMessage,
)
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    encode_base64_json,
)
from nexus_web.runtime.webui.state.registry import StateProviderSchema
from nexus_web.runtime.webui.state.scheduler import StateCleanupReason, WebUIStateScheduler
from qa.tests._webui_tokens import (
    NEXUS_WEB_STATE_PLUGIN_READ,
)
from qa.tests.runtime._runtime_test_state import reset_draw_loop_state
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _animation_request,
    _create_registered_window_session,
    _decode_host_message_batch,
    _decode_last_webui_response,
    _decode_webui_response_data,
    _FakeWebUIHelper,
    _ready_request,
    _register_demo_state,
    _subscribe_state,
    _webui_session_request,
    _window_request,
)


def test_webui_lifecycle_ready_is_host_confirmed_handshake() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_ready",
            client_key="client.webui_ready",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(_ready_request(session=session, request_id="request-ready")),
                surface_id=session.surface_id,
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).pump_session(session, helper)
    response = _decode_last_webui_response(helper)

    assert count == 1
    assert response["ok"] is True
    assert response["channel"] == "lifecycle"
    assert response["method"] == "lifecycle.ready"
    result = cast(dict[str, JSONValue], response["result"])
    assert result["wireRevision"] == 1
    assert result["connectionEpoch"] == session.connection_epoch
    assert result["features"] == []
    assert "disconnected" in cast(list[JSONValue], result["lifecycleKinds"])
    assert "reconnected" in cast(list[JSONValue], result["lifecycleKinds"])
    assert "sessionId" not in result
    assert "documentId" not in result


def test_webui_animation_redraw_lease_updates_host_draw_loop_state() -> None:
    reset_draw_loop_state()
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_animation",
            client_key="client.webui_animation",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _animation_request(session=session, request_id="request-animation", ttl_ms=2500.0, fps=200.0)
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        count = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).pump_session(session, helper)
        response = _decode_last_webui_response(helper)
        state = host_draw_loop.get_web_host_draw_loop_state()
        lease = state.animation_redraw_leases.get(session.session_id)
    finally:
        reset_draw_loop_state()

    assert count == 1
    assert response["ok"] is True
    assert response["channel"] == "animation"
    assert response["method"] == "animation.redrawLease"
    result = cast(dict[str, JSONValue], response["result"])
    assert result["active"] is True
    assert result["ttlMs"] == 2000.0
    assert result["fps"] == 144.0
    assert lease is not None
    assert lease.session_id == session.session_id
    assert lease.fps == 144.0


def test_webui_animation_redraw_lease_rejects_untrusted_document() -> None:
    reset_draw_loop_state()
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_animation_remote",
            client_key="client.webui_animation_remote",
            source=WebSourceInfo(kind=WebSourceKind.REMOTE_URL, value="https://example.com/index.html"),
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _animation_request(session=session, request_id="request-animation-remote", ttl_ms=500.0, fps=60.0)
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        count = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).pump_session(session, helper)
        response = _decode_last_webui_response(helper)
        error = cast(dict[str, JSONValue], response["error"])
        state = host_draw_loop.get_web_host_draw_loop_state()
    finally:
        reset_draw_loop_state()

    assert count == 1
    assert response["ok"] is False
    assert response["channel"] == "animation"
    assert error["code"] == "origin_not_allowed"
    assert state.animation_redraw_leases == {}


def test_webui_window_close_resolves_before_deferred_close(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    clear_web_window_records()
    store = WebSessionStore()
    session = _create_registered_window_session(
        store,
        tmp_path,
        plugin_id="plugin.webui_window_close",
        client_key="client.webui_window_close",
        window_key="main",
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _window_request(session=session, request_id="request-window-close", reason="normal_map_close")
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    closed: list[CloseCurrentWindowCommand] = []

    def fake_execute_close(
        command: CloseCurrentWindowCommand,
        *,
        session_store: WebSessionStore,
        host_port: object,
    ) -> bool:
        del host_port
        closed.append(command)
        session_store.close(command.session_id)
        get_web_window_registry().close(plugin_id=command.plugin_id, window_key=command.window_key)
        return True

    monkeypatch.setattr(
        "nexus_web.runtime.session.webui.event_pump.execute_close_current_window",
        fake_execute_close,
    )

    try:
        assert pump.pump_session(session, helper) == 1
        response = _decode_last_webui_response(helper)
        result = cast(dict[str, JSONValue], response["result"])

        assert response["ok"] is True
        assert response["channel"] == "window"
        assert response["method"] == "window.close"
        assert result == {"closed": True}
        assert closed == []
        assert len(pump.deferred_window_operations) == 1

        helper.delivery_status = "pending"
        next_helper = _FakeWebUIHelper(())
        assert pump.pump_session(session, next_helper) == 0
        assert closed == []
        assert len(pump.deferred_window_operations) == 1
        helper.delivery_status = "dispatched"
        assert pump.pump_session(session, next_helper) == 1
        assert len(closed) == 1
        assert closed[0].reason == "normal_map_close"
        assert next_helper.sent_page_data == []
    finally:
        clear_web_window_records()


def test_webui_window_close_rejects_target_drift(tmp_path: Path) -> None:
    clear_web_window_records()
    store = WebSessionStore()
    session = _create_registered_window_session(
        store,
        tmp_path,
        plugin_id="plugin.webui_window_drift",
        client_key="client.webui_window_drift",
        window_key="main",
    )
    get_web_window_registry().bind_session(
        plugin_id=session.plugin_id,
        window_key="main",
        session_id=session.session_id,
        surface_id="surface.drift",
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(_window_request(session=session, request_id="request-window-drift")),
                surface_id=session.surface_id,
            ),
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())

    try:
        assert pump.pump_session(session, helper) == 1
        response = _decode_last_webui_response(helper)
        error = cast(dict[str, JSONValue], response["error"])

        assert response["ok"] is False
        assert error["code"] == WebUIErrorCode.RESOURCE_NOT_AVAILABLE.value
        assert pump.deferred_window_operations == []
    finally:
        clear_web_window_records()


def test_webui_window_close_rejects_explicit_target_payload(tmp_path: Path) -> None:
    clear_web_window_records()
    store = WebSessionStore()
    session = _create_registered_window_session(
        store,
        tmp_path,
        plugin_id="plugin.webui_window_target",
        client_key="client.webui_window_target",
        window_key="main",
    )
    request = _window_request(session=session, request_id="request-window-target")
    request["payload"] = {"windowKey": "other"}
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
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())

    try:
        assert pump.pump_session(session, helper) == 1
        response = _decode_last_webui_response(helper)
        error = cast(dict[str, JSONValue], response["error"])

        assert response["ok"] is False
        assert error["code"] == WebUIErrorCode.INVALID_PARAMS.value
        assert pump.deferred_window_operations == []
    finally:
        clear_web_window_records()


def test_webui_window_close_rejects_explicit_target_envelope(tmp_path: Path) -> None:
    clear_web_window_records()
    store = WebSessionStore()
    session = _create_registered_window_session(
        store,
        tmp_path,
        plugin_id="plugin.webui_window_envelope_target",
        client_key="client.webui_window_envelope_target",
        window_key="main",
    )
    request = _window_request(session=session, request_id="request-window-envelope-target")
    request["windowKey"] = "other"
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
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())

    try:
        assert pump.pump_session(session, helper) == 1
        response = _decode_last_webui_response(helper)
        error = cast(dict[str, JSONValue], response["error"])

        assert response["ok"] is False
        assert error["code"] == WebUIErrorCode.INVALID_PARAMS.value
        assert pump.deferred_window_operations == []
    finally:
        clear_web_window_records()


def test_webui_window_close_uses_request_budget(tmp_path: Path) -> None:
    clear_web_window_records()
    store = WebSessionStore()
    session = _create_registered_window_session(
        store,
        tmp_path,
        plugin_id="plugin.webui_window_budget",
        client_key="client.webui_window_budget",
        window_key="main",
    )
    events = tuple(
        WebUIHelperEvent(
            sequence=index,
            kind="ordered",
            payload=encode_base64_json(_window_request(session=session, request_id=f"request-window-budget-{index}")),
            surface_id=session.surface_id,
        )
        for index in range(RATE_LIMIT_PER_WINDOW + 1)
    )
    helper = _FakeWebUIHelper(events)
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())

    try:
        assert pump.pump_session(session, helper) == RATE_LIMIT_PER_WINDOW + 1
        first_response = _decode_webui_response_data(helper.sent_page_data[0][1])
        last_response = _decode_last_webui_response(helper)
        last_error = cast(dict[str, JSONValue], last_response["error"])

        assert first_response["ok"] is True
        assert last_response["ok"] is False
        assert last_error["code"] == WebUIErrorCode.RATE_LIMITED.value
        assert len(pump.deferred_window_operations) == RATE_LIMIT_PER_WINDOW
    finally:
        clear_web_window_records()


def test_webui_clear_session_discards_deferred_window_close(tmp_path: Path) -> None:
    clear_web_window_records()
    store = WebSessionStore()
    session = _create_registered_window_session(
        store,
        tmp_path,
        plugin_id="plugin.webui_window_clear",
        client_key="client.webui_window_clear",
        window_key="main",
    )
    document_id = session.document_id
    assert document_id is not None
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    pump.deferred_window_operations.append(
        PendingWindowClose(
            CloseCurrentWindowCommand(
                plugin_id=session.plugin_id,
                client_key=session.client_key,
                window_key="main",
                session_id=session.session_id,
                document_id=document_id,
                surface_id=session.surface_id,
                reason="test_clear",
            ),
            _FakeWebUIHelper(()),
            PageDataTarget(document_id, "ctx", 1, 1),
            1,
        )
    )

    try:
        pump.clear_session(session)

        assert pump.deferred_window_operations == []
    finally:
        clear_web_window_records()


def test_webui_clear_session_stales_pending_resource_io_operation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clear_web_window_records()
    store = WebSessionStore()
    session = _create_registered_window_session(
        store,
        tmp_path,
        plugin_id="plugin.webui_resource_io_clear",
        client_key="client.webui_resource_io_clear",
        window_key="main",
    )
    registry = ResourceOperationRegistry()
    start = registry.start_operation(
        binding=ResourceOperationBinding.from_session(session),
        kind="commit_save",
        modal=False,
    )
    assert start.operation_id is not None
    monkeypatch.setattr(resource_io_wire, "get_resource_operation_registry", lambda: registry)

    try:
        WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).clear_session(session)

        assert registry.describe_operation(start.operation_id) is None
    finally:
        clear_web_window_records()


def test_webui_lifecycle_ready_rejects_wrong_session() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_ready_wrong_session",
            client_key="client.webui_ready_wrong_session",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    request = _ready_request(session=session, request_id="request-ready-wrong-session")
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

    count = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort()).pump_session(session, helper)
    response = _decode_last_webui_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert count == 1
    assert response["ok"] is False
    assert response["channel"] == "lifecycle"
    assert response["method"] == "lifecycle.ready"
    assert error["code"] == WebUIErrorCode.SESSION_CLOSED.value


@pytest.mark.parametrize("reason", ("session_closed", "disconnected"))
def test_webui_clear_session_notifies_active_subscriptions(reason: str) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id=f"plugin.webui_state_clear_{reason}",
            client_key=f"client.webui_state_clear_{reason}",
        )
    )
    context = _register_demo_state(session)
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    try:
        _subscribe_state(pump, session, request_id=f"request-state-clear-{reason}")
        helper = _FakeWebUIHelper(())

        pump.clear_session(session, helper, reason=cast(StateCleanupReason, reason))
        messages = _decode_host_message_batch(helper.sent_page_data[-1][1])
    finally:
        context.unregister()

    expected_epoch = session.connection_epoch + 1 if reason == "disconnected" else session.connection_epoch
    assert messages == [
        {
            "protocolVersion": 1,
            "channel": "lifecycle",
            "kind": reason,
            "sessionId": session.session_id,
            "documentId": session.document_id,
            "payload": {
                "surfaceId": session.surface_id,
                "subscriptions": 1,
                "connectionEpoch": expected_epoch,
            },
        }
    ]
    latest = store.get_session(session.session_id)
    assert latest is not None
    assert latest.connection_epoch == expected_epoch


def test_webui_disconnected_notifies_ready_document_without_subscriptions() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_clear_empty_disconnect",
            client_key="client.webui_state_clear_empty_disconnect",
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    helper = _FakeWebUIHelper(())

    pump.clear_session(session, helper, reason="disconnected")

    messages = _decode_host_message_batch(helper.sent_page_data[-1][1])
    expected_epoch = session.connection_epoch + 1
    assert messages == [
        {
            "protocolVersion": 1,
            "channel": "lifecycle",
            "kind": "disconnected",
            "sessionId": session.session_id,
            "documentId": session.document_id,
            "payload": {
                "surfaceId": session.surface_id,
                "subscriptions": 0,
                "connectionEpoch": expected_epoch,
            },
        }
    ]
    latest = store.get_session(session.session_id)
    assert latest is not None
    assert latest.connection_epoch == expected_epoch


def test_webui_pending_lifecycle_messages_are_bounded() -> None:
    scheduler = WebUIStateScheduler()

    scheduler._queue_lifecycle_messages(
        tuple(
            HostMessage(
                channel="lifecycle",
                kind="session_closed",
                session_id=f"session.{index}",
                document_id=f"document.{index}",
                payload={"surfaceId": f"surface.{index}"},
            )
            for index in range(130)
        )
    )

    assert len(scheduler._pending_lifecycle_messages) == 128
    assert scheduler._pending_lifecycle_messages[0].session_id == "session.2"


def test_webui_pending_lifecycle_messages_drop_stale_document_for_surface() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_stale_pending",
            client_key="client.webui_stale_pending",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    original_document_id = session.document_id
    assert isinstance(original_document_id, str)
    rotated = store.activate_context(
        session.session_id,
        document_id=f"doc_fresh_{session.session_id}",
        context_token=f"ctx_fresh_{session.session_id}",
        url="file:///tmp/index.html?fresh=1",
        trusted=True,
        helper_epoch=1,
    )
    scheduler = WebUIStateScheduler()
    scheduler._pending_lifecycle_messages = [
        HostMessage(
            channel="lifecycle",
            kind="stale",
            session_id=session.session_id,
            document_id=original_document_id,
            payload={"surfaceId": session.surface_id},
        ),
        HostMessage(
            channel="lifecycle",
            kind="session_closed",
            session_id="session.other",
            document_id="document.other",
            payload={"surfaceId": "surface.other"},
        ),
    ]

    assert scheduler.flush_session(session=rotated) == ()
    assert len(scheduler._pending_lifecycle_messages) == 1
    assert scheduler._pending_lifecycle_messages[0].session_id == "session.other"


def test_webui_client_dispose_clears_state_subscriptions() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_state_client_dispose",
            client_key="client.webui_state_client_dispose",
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    try:
        bridge = create_webui_bridge(context)
        bridge.state(
            "plugin.demo",
            lambda query, state_context: {"item": {"id": "plugin.demo", "type": "mock", "status": "ready"}},
            schema=StateProviderSchema(
                fields={"id": {"type": "string"}, "type": {"type": "string"}, "status": {"type": "string"}},
                default_fields=("id", "type", "status"),
                permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
            ),
        )
        _subscribe_state(pump, session, request_id="request-state-client-dispose")
        assert pump.state_scheduler._subscriptions

        context.unregister()

        assert pump.state_scheduler._subscriptions == {}
        helper = _FakeWebUIHelper(())
        assert pump.pump_session(session, helper) == 1
        messages = _decode_host_message_batch(helper.sent_page_data[-1][1])
        assert messages[0]["kind"] == "session_closed"
        assert messages[0]["documentId"] == session.document_id
    finally:
        context.unregister()


@pytest.mark.parametrize("stale", [False, True])
def test_native_menu_result_uses_current_page_bounded_delivery(stale: bool) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(plugin_id="plugin.native_menu", client_key="client.native_menu")
    )
    payload = encode_base64_json(
        {
            "channel": "@nexus.native_select",
            "version": 2,
            "sequence": 1,
            "elementKey": "select_1",
            "status": "cancelled",
            "selectedIndex": -1,
        }
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=payload,
                surface_id=session.surface_id,
                context_token="old-context" if stale else f"ctx_test_{session.surface_id}",
                helper_epoch=1,
                coalesce_key="@nexus.native_select",
            ),
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    assert pump.pump_session(session, helper) == (0 if stale else 1)
    assert helper.sent_page_data == ([] if stale else [(session.surface_id, (PageDataMessage("host", payload),))])


def test_native_menu_result_admission_failure_ends_own_session() -> None:
    class FullHelper(_FakeWebUIHelper):
        @override
        def send_page_data(
            self, surface_id: str, *, target: PageDataTarget, messages: tuple[PageDataMessage, ...]
        ) -> PageDataWrite:
            return "would_block"

    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(plugin_id="plugin.native_menu", client_key="client.native_menu")
    )
    helper = FullHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json({"channel": "@nexus.native_select"}),
                surface_id=session.surface_id,
                coalesce_key="@nexus.native_select",
            ),
        )
    )
    failures: list[str] = []
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    pump.set_session_failure_handler(lambda session_id, reason: failures.append(session_id))
    assert pump.pump_session(session, helper) == 0
    assert failures == [session.session_id]
