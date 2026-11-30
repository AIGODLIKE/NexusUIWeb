from __future__ import annotations

from dataclasses import replace
from typing import cast

import pytest

from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.contracts.window import WebWindowRect
from nexus_web.runtime.session.state.store import WebSessionStore as RuntimeWebSessionStore
from nexus_web.runtime.session.webui import support as webui_session_support
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.protocol import WebUIStateRequest
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    encode_base64_json,
)
from nexus_web.runtime.webui.session_identity import (
    connection_identity_matches,
    current_document_id_for_request,
    document_identity_matches_request,
    session_can_receive_messages,
)
from nexus_web.runtime.webui.state.types import StateReconcileRequest
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _context_event,
    _decode_last_webui_response,
    _FakeWebUIHelper,
    _register_demo_state,
    _subscribe_state,
)
from qa.tests.runtime.webui._session_host_port_fake import FakeWebSessionHostPort


def test_old_page_cleanup_does_not_fail_refreshed_context() -> None:
    store = WebSessionStore()
    old = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.stale_delivery",
            client_key="client.stale_delivery",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    context = _register_demo_state(old)
    try:
        _subscribe_state(pump, old, request_id="subscribe-before-refresh")
        store.remember_page_generation(old.session_id, helper_epoch=1, page_generation=2)
        refreshed = store.activate_context(
            old.session_id,
            document_id="new_document",
            context_token="new_context",
            url=old.source.value,
            trusted=True,
            helper_epoch=1,
        )
        helper = _FakeWebUIHelper(())
        pump.clear_session(old, helper)
    finally:
        context.unregister()
    current = store.get_session(old.session_id)
    assert current is not None and current.status == refreshed.status
    assert current.document_id == refreshed.document_id
    assert helper.sent_page_data == []


def _identity_test_session() -> WebSessionInfo:
    store = RuntimeWebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.identity",
            client_key="client.identity",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    return store.activate_context(
        session.session_id,
        document_id="document.identity",
        context_token="context.identity",
        url="file:///tmp/index.html",
        trusted=True,
        helper_epoch=1,
    )


def _identity_for_session(session: WebSessionInfo) -> StateReconcileRequest:
    document_id = session.document_id
    assert document_id is not None
    return StateReconcileRequest(
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        surface_id=session.surface_id,
        session_id=session.session_id,
        document_id=document_id,
        connection_epoch=session.connection_epoch,
        state_keys=(),
    )


def _request_for_session(session: WebSessionInfo) -> WebUIStateRequest:
    document_id = session.document_id
    assert document_id is not None
    return WebUIStateRequest(
        request_id="request.identity",
        session_id=session.session_id,
        document_id=document_id,
        method="state.unsubscribe",
        key=None,
        query=None,
        subscription_id="subscription.identity",
    )


def test_current_document_request_requires_live_matching_session_and_document() -> None:
    session = _identity_test_session()
    request = _request_for_session(session)

    assert current_document_id_for_request(session=session, request=request) == session.document_id
    assert (
        current_document_id_for_request(session=session, request=replace(request, session_id="session.other")) is None
    )
    assert (
        current_document_id_for_request(session=session, request=replace(request, document_id="document.other")) is None
    )
    assert current_document_id_for_request(session=replace(session, document_id=None), request=request) is None


def test_document_identity_matches_all_five_fields_but_ignores_connection_epoch() -> None:
    session = _identity_test_session()
    request = _request_for_session(session)
    identity = _identity_for_session(session)

    assert document_identity_matches_request(identity, session=session, request=request)
    assert document_identity_matches_request(
        replace(identity, connection_epoch=identity.connection_epoch + 1),
        session=session,
        request=request,
    )
    mismatches = (
        replace(identity, plugin_id="plugin.other"),
        replace(identity, client_key="client.other"),
        replace(identity, surface_id="surface.other"),
        replace(identity, session_id="session.other"),
        replace(identity, document_id="document.other"),
    )
    assert all(
        not document_identity_matches_request(candidate, session=session, request=request) for candidate in mismatches
    )


def test_connection_identity_requires_all_document_fields() -> None:
    identity = _identity_for_session(_identity_test_session())

    assert connection_identity_matches(identity, identity)
    mismatches = (
        replace(identity, plugin_id="plugin.other"),
        replace(identity, client_key="client.other"),
        replace(identity, surface_id="surface.other"),
        replace(identity, session_id="session.other"),
        replace(identity, document_id="document.other"),
    )
    assert all(not connection_identity_matches(candidate, identity) for candidate in mismatches)


def test_connection_identity_requires_matching_connection_epoch() -> None:
    identity = _identity_for_session(_identity_test_session())

    assert not connection_identity_matches(
        replace(identity, connection_epoch=identity.connection_epoch + 1),
        identity,
    )


def test_message_receipt_preserves_hidden_terminal_and_closing_boundaries() -> None:
    session = replace(_identity_test_session(), hidden=False, status=WebSessionStatus.RUNNING)

    assert session_can_receive_messages(session)
    assert session_can_receive_messages(replace(session, status=WebSessionStatus.CLOSING))
    assert not session_can_receive_messages(replace(session, document_id=None))
    assert not session_can_receive_messages(replace(session, hidden=True))
    for status in (WebSessionStatus.HIDDEN, WebSessionStatus.CLOSED, WebSessionStatus.ERROR):
        assert not session_can_receive_messages(replace(session, status=status))


def test_webui_event_pump_stores_text_focus_snapshot() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui",
            client_key="client.webui",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=12,
                kind="text_focus",
                payload=encode_base64_json(
                    {
                        "focused": True,
                        "editable": True,
                        "element_tag": "TEXTAREA" + ("x" * 40),
                    }
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
    updated = store.get_session(session.session_id)

    assert count == 1
    assert updated is not None
    assert updated.text_focus is not None
    assert updated.text_focus.version == 12
    assert updated.text_focus.focused is True
    assert updated.text_focus.editable is True
    assert updated.text_focus.element_tag == ("TEXTAREA" + ("x" * 40))[:32]


def test_webui_event_pump_ignores_stale_text_focus_snapshot() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui",
            client_key="client.webui",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=12,
                kind="text_focus",
                payload=encode_base64_json({"focused": True, "editable": True, "element_tag": "TEXTAREA"}),
                surface_id=session.surface_id,
            ),
            WebUIHelperEvent(
                sequence=11,
                kind="text_focus",
                payload=encode_base64_json({"focused": False, "editable": False, "element_tag": "BODY"}),
                surface_id=session.surface_id,
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
    updated = store.get_session(session.session_id)

    assert count == 1
    assert updated is not None
    assert updated.text_focus is not None
    assert updated.text_focus.version == 12
    assert updated.text_focus.focused is True
    assert updated.text_focus.editable is True
    assert updated.text_focus.element_tag == "TEXTAREA"


def test_webui_event_pump_stores_and_clears_popup_rect() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui",
            client_key="client.webui",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())

    show_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=21,
                kind="popup_rect",
                payload="1,10,20,180,90",
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, show_helper) == 1
    shown = store.get_session(session.session_id)
    assert shown is not None
    assert shown.popup_rect == WebWindowRect(x=10, y=20, width=180, height=90)

    hide_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=22,
                kind="popup_rect",
                payload="0",
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(shown, hide_helper) == 1
    hidden = store.get_session(session.session_id)
    assert hidden is not None
    assert hidden.popup_rect is None


def test_webui_browser_state_uses_camel_case_history_fields_only() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.browser_state_camel",
            client_key="client.browser_state_camel",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    snake_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="browser_state",
                payload=encode_base64_json(
                    {
                        "url": "file:///tmp/index.html",
                        "title": "Demo",
                        "can_go_back": True,
                        "can_go_forward": True,
                        "loading": False,
                    }
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())

    assert pump.pump_session(session, snake_helper) == 1
    snake_state = store.get_session(session.session_id)
    assert snake_state is not None
    assert snake_state.can_go_back is False
    assert snake_state.can_go_forward is False

    camel_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=2,
                kind="browser_state",
                payload=encode_base64_json(
                    {
                        "url": "file:///tmp/index.html",
                        "title": "Demo",
                        "canGoBack": True,
                        "canGoForward": True,
                        "loading": False,
                    }
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(snake_state, camel_helper) == 1
    camel_state = store.get_session(session.session_id)
    assert camel_state is not None
    assert camel_state.can_go_back is True
    assert camel_state.can_go_forward is True


def test_webui_state_parse_failure_returns_structured_response_when_request_is_identifiable() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_state_error",
            client_key="client.webui_state_error",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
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
                        "method": "state.get",
                        "requestId": "request-state-malformed",
                        "sessionId": session.session_id,
                        "documentId": document_id,
                    }
                ),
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
    assert error["code"] == WebUIErrorCode.INVALID_MESSAGE.value


def test_webui_unknown_method_returns_structured_response_when_request_is_identifiable() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_unknown_method",
            client_key="client.webui_unknown_method",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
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
                        "method": "state.unknown",
                        "requestId": "request-state-unknown-method",
                        "sessionId": session.session_id,
                        "documentId": document_id,
                    }
                ),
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
    assert response["method"] == "state.unknown"
    assert error["code"] == WebUIErrorCode.INVALID_MESSAGE.value


def test_webui_empty_method_parse_failure_is_dropped_without_breaking_pump() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_empty_method",
            client_key="client.webui_empty_method",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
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
                        "method": "",
                        "requestId": "request-state-empty-method",
                        "sessionId": session.session_id,
                        "documentId": document_id,
                    }
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())

    assert pump.pump_session(session, helper) == 0
    assert helper.sent_page_data == []


def test_webui_document_trust_uses_activated_context_not_browser_state_url() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_missing_url",
            client_key="client.webui_missing_url",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )

    assert webui_session_support.webui_document_is_trusted(replace(session, current_url=None))
    assert not webui_session_support.webui_document_is_trusted(replace(session, document_id=None))


def test_local_file_document_trust_normalizes_host_like_cef() -> None:
    assert webui_session_support.local_file_document_key(
        "file://LOCALHOST/tmp/index.html?source=host"
    ) == webui_session_support.local_file_document_key("file://localhost/tmp/index.html?source=context")


def test_local_file_document_trust_accepts_virtual_localhost_origins() -> None:
    origin = "local-11111111111111111111111111111111.22222222222222222222222222222222.localhost"
    key = webui_session_support.local_file_document_key(f"http://{origin}/ui/index.html?tab=settings#panel")
    assert key == ("http", origin, "/ui/index.html")
    assert key == webui_session_support.local_file_document_key(f"http://{origin}/ui/index.html")
    assert webui_session_support.local_file_document_key("nexus-web://resource/token") is None
    assert webui_session_support.local_file_document_key("nexus-web://upload/token") is None
    assert webui_session_support.local_file_document_key(f"nexus-web://{origin}/x") is None
    assert (
        webui_session_support.local_file_document_key(
            "http://LOCAL-11111111111111111111111111111111.22222222222222222222222222222222.localhost/x"
        )
        is None
    )
    assert webui_session_support.local_file_document_key(f"http://user@{origin}/x") is None
    assert webui_session_support.local_file_document_key(f"http://{origin}:80/x") is None
    assert webui_session_support.local_file_document_key("https://example.test/") is None


def test_webui_context_created_rotates_identity_without_post_load_injection() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_load",
            client_key="client.webui_load",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    original_document_id = session.document_id
    helper = _FakeWebUIHelper(
        (
            _context_event(
                session=session,
                sequence=1,
                kind="context_created",
                document_id=f"doc_fresh_{session.session_id}",
                context_token=f"ctx_fresh_{session.session_id}",
                url="file:///tmp/index.html?tab=settings#panel",
                trusted=True,
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
    updated = store.get_session(session.session_id)

    assert count == 1
    assert updated is not None
    assert updated.document_id is not None
    assert updated.document_id != original_document_id
    assert updated.current_url == "file:///tmp/index.html?tab=settings#panel"
    assert helper.sent_page_data == []


def test_local_session_waits_for_context_even_when_first_frame_arrives_first() -> None:
    store = RuntimeWebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_barrier",
            client_key="client.webui_barrier",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )

    assert session.document_id is None
    assert store.mark_first_frame_ready(session.session_id, "first frame") is None
    waiting = store.get_session(session.session_id)
    assert waiting is not None
    assert waiting.status == WebSessionStatus.WAITING_FIRST_FRAME

    helper = _FakeWebUIHelper(
        (
            _context_event(
                session=session,
                sequence=1,
                kind="context_created",
                document_id="doc.barrier",
                context_token="ctx.barrier",
                url="file:///tmp/index.html",
                trusted=True,
            ),
        )
    )
    assert (
        WebUIEventPump(
            session_store=store,
            host_port=FakeWebSessionHostPort(),
        ).pump_session(waiting, helper)
        == 1
    )

    running = store.get_session(session.session_id)
    assert running is not None
    assert running.status == WebSessionStatus.RUNNING
    assert running.document_id == "doc.barrier"


def test_context_replacement_requires_new_frame_and_ignores_late_old_release() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_reload",
            client_key="client.webui_reload",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    running = store.mark_first_frame_ready(session.session_id, "first frame")
    assert running is not None
    old_document_id = running.document_id
    old_identity = store.current_context_identity(session.session_id)
    assert isinstance(old_document_id, str)
    assert old_identity is not None
    old_context_token = old_identity[1]
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())

    replacement = _context_event(
        session=running,
        sequence=1,
        kind="context_created",
        document_id="doc.reloaded",
        context_token="ctx.reloaded",
        url="file:///tmp/index.html?reload=1",
        trusted=True,
    )
    assert pump.pump_session(running, _FakeWebUIHelper((replacement,))) == 1
    waiting = store.get_session(session.session_id)
    assert waiting is not None
    assert waiting.status == WebSessionStatus.WAITING_FIRST_FRAME
    assert waiting.document_id == "doc.reloaded"

    refreshed = store.mark_first_frame_ready(session.session_id, "reloaded frame")
    assert refreshed is not None
    late_release = _context_event(
        session=refreshed,
        sequence=2,
        kind="context_released",
        document_id=old_document_id,
        context_token=old_context_token,
        url="file:///tmp/index.html",
        trusted=True,
    )
    assert pump.pump_session(refreshed, _FakeWebUIHelper((late_release,))) == 0
    current = store.get_session(session.session_id)
    assert current is not None
    assert current.status == WebSessionStatus.RUNNING
    assert current.document_id == "doc.reloaded"


@pytest.mark.parametrize(
    ("source", "load_url"),
    (
        (
            WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
            "file:///tmp/other.html?tab=settings",
        ),
        (
            WebSourceInfo(
                kind=WebSourceKind.REMOTE_URL,
                value="http://127.0.0.1:5173/index.html",
                source_role="dev_server",
            ),
            "http://127.0.0.1:5173/index.html?tab=settings",
        ),
        (
            WebSourceInfo(
                kind=WebSourceKind.REMOTE_URL,
                value="https://example.com/index.html",
                source_role="remote_page",
            ),
            "https://example.com/index.html?tab=settings",
        ),
    ),
)
def test_webui_context_created_rejects_bridge_for_untrusted_document_urls(
    source: WebSourceInfo,
    load_url: str,
) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_load_rejected",
            client_key="client.webui_load_rejected",
            source=source,
        )
    )
    helper = _FakeWebUIHelper(
        (
            _context_event(
                session=session,
                sequence=1,
                kind="context_created",
                document_id=f"doc_untrusted_{session.session_id}",
                context_token=f"ctx_untrusted_{session.session_id}",
                url=load_url,
                trusted=False,
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)

    assert count == 1
    updated = store.get_session(session.session_id)
    assert updated is not None
    assert updated.document_id is None
    assert helper.sent_page_data == []
