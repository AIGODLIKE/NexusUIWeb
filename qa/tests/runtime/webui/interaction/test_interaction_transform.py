from __future__ import annotations

import math
from typing import cast

import pytest

from nexus_web.client_context import create_client_context
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.budget import RATE_LIMIT_PER_WINDOW
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.interaction.transform_backend import (
    InteractionTransformPreviewError,
    InteractionTransformRotationBaseline,
    discard_interaction_transform_backend,
)
from nexus_web.runtime.webui.interaction.transform_controller import (
    MAX_INTERACTION_TRANSFORM_UPDATES_PER_PUMP,
    cancel_all_interaction_transform_transactions,
)
from nexus_web.runtime.webui.interaction.transform_protocol import parse_interaction_transform_update
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    WebUIProtocolError,
    encode_base64_json,
)
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _decode_last_webui_response,
    _decode_webui_response_data,
    _FakeWebUIHelper,
    _webui_session_request,
)
from qa.tests.runtime.webui._session_host_port_fake import FakeWebSessionHostPort
from qa.tests.runtime.webui.interaction._interaction_fakes import (
    _FakeInteractionTransformBackend,
    _flush_interaction_timer_response,
    _interaction_transform_begin_payload,
    _interaction_transform_cancel_payload,
    _interaction_transform_end_payload,
    _interaction_transform_event,
    _interaction_transform_request,
    _interaction_transform_update_payload,
    _valid_interaction_transform_update,
    _webui_pump_with_interaction_backend,
)


def test_webui_interaction_transform_end_commits_payload_final_value_and_clears_ledger() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_end",
            client_key="client.webui_interaction_transform_end",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-end-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    end_helper = _FakeWebUIHelper(
        (
            _interaction_transform_event(session=session, seq=2, value=(2.0, 2.0, 2.0)),
            WebUIHelperEvent(
                sequence=3,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-end",
                        method="interaction.transform.end",
                        payload=_interaction_transform_end_payload(seq=3, value=(9.0, 9.0, 9.0)),
                    )
                ),
                surface_id=session.surface_id,
            ),
            _interaction_transform_event(session=session, seq=4, payload_seq=2, value=(1.0, 1.0, 1.0)),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, end_helper) == 2
    assert end_helper.sent_page_data == []
    assert backend.commit_writes == []
    response = _flush_interaction_timer_response(pump, backend, session)
    result = cast(dict[str, JSONValue], response["result"])

    assert response["ok"] is True
    assert result["action"] == "commit"
    assert result["writeErrors"] == 0
    assert result["previewErrors"] == 0
    assert result["undoPushed"] is True
    assert [write.value for write in backend.commit_writes] == [(9.0, 9.0, 9.0)]
    assert backend.writes == []
    assert pump.interaction_transform.controller.transactions == {}
    assert pump.interaction_transform.controller.latest_values == {}


def test_webui_interaction_transform_clear_session_drops_pending_timer_response() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_pending_response",
            client_key="client.webui_interaction_transform_pending_response",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-pending-response-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    end_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=2,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-pending-response-end",
                        method="interaction.transform.end",
                        payload=_interaction_transform_end_payload(seq=2, value=(9.0, 9.0, 9.0)),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, end_helper) == 1
    assert end_helper.sent_page_data == []
    backend.flush_once()
    assert pump.interaction_transform.controller.pending_responses

    pump.clear_session(session)

    assert pump.interaction_transform.controller.pending_responses == []


def test_webui_interaction_transform_stale_document_pending_response_is_dropped() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_stale_response",
            client_key="client.webui_interaction_transform_stale_response",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-stale-response-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    end_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=2,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-stale-response-end",
                        method="interaction.transform.end",
                        payload=_interaction_transform_end_payload(seq=2, value=(9.0, 9.0, 9.0)),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, end_helper) == 1
    backend.flush_once()
    assert pump.interaction_transform.controller.pending_responses

    refreshed = store.activate_context(
        session.session_id,
        document_id=f"doc_fresh_{session.session_id}",
        context_token=f"ctx_fresh_{session.session_id}",
        url="file:///tmp/index.html",
        trusted=True,
        helper_epoch=1,
    )
    helper = _FakeWebUIHelper(())
    assert pump.pump_session(refreshed, helper) == 0

    assert helper.sent_page_data == []
    assert pump.interaction_transform.controller.pending_responses == []


def test_webui_interaction_transform_cancel_restores_baseline_without_undo() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_cancel",
            client_key="client.webui_interaction_transform_cancel",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-cancel-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    cancel_helper = _FakeWebUIHelper(
        (
            _interaction_transform_event(session=session, seq=2, value=(7.0, 8.0, 9.0)),
            WebUIHelperEvent(
                sequence=3,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-cancel",
                        method="interaction.transform.cancel",
                        payload=_interaction_transform_cancel_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, cancel_helper) == 2
    assert cancel_helper.sent_page_data == []
    assert backend.restore_writes == []
    response = _flush_interaction_timer_response(pump, backend, session)
    result = cast(dict[str, JSONValue], response["result"])

    assert result["action"] == "cancel"
    assert result["writeErrors"] == 0
    assert [write.value for write in backend.restore_writes] == [(1.0, 2.0, 3.0)]
    assert backend.commit_writes == []
    assert "undoPushed" not in result
    assert pump.interaction_transform.controller.transactions == {}


def test_webui_interaction_transform_end_rejects_stale_final_seq() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_stale_end",
            client_key="client.webui_interaction_transform_stale_end",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-stale-end-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    end_helper = _FakeWebUIHelper(
        (
            _interaction_transform_event(session=session, seq=2, payload_seq=5, value=(5.0, 5.0, 5.0)),
            WebUIHelperEvent(
                sequence=3,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-stale-end",
                        method="interaction.transform.end",
                        payload=_interaction_transform_end_payload(seq=4, value=(4.0, 4.0, 4.0)),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, end_helper) == 2
    error = cast(dict[str, JSONValue], _decode_last_webui_response(end_helper)["error"])

    assert error["code"] == WebUIErrorCode.INTERACTION_STALE.value
    assert backend.commit_writes == []
    assert pump.interaction_transform.controller.transactions


def test_webui_interaction_transform_end_requires_all_active_targets() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_full_end",
            client_key="client.webui_interaction_transform_full_end",
        )
    )
    backend = _FakeInteractionTransformBackend(
        baselines={
            ("obj:101", "location"): (1.0, 2.0, 3.0),
            ("obj:102", "scale"): (1.0, 1.0, 1.0),
        }
    )
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_payload: dict[str, JSONValue] = {
        "interactionId": "itx_1",
        "targets": [
            {"targetId": "obj:101", "propertyPath": "location"},
            {"targetId": "obj:102", "propertyPath": "scale"},
        ],
    }
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-full-end-begin",
                        method="interaction.transform.begin",
                        payload=begin_payload,
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    end_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=2,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-full-end",
                        method="interaction.transform.end",
                        payload=_interaction_transform_end_payload(seq=2, value=(2.0, 2.0, 2.0)),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, end_helper) == 1
    error = cast(dict[str, JSONValue], _decode_last_webui_response(end_helper)["error"])

    assert error["code"] == WebUIErrorCode.INVALID_PARAMS.value
    assert backend.commit_writes == []


def test_webui_interaction_transform_cancel_reports_restore_errors() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_cancel_error",
            client_key="client.webui_interaction_transform_cancel_error",
        )
    )
    backend = _FakeInteractionTransformBackend(
        restore_errors=(
            InteractionTransformPreviewError(
                target_id="obj:101",
                property_path="location",
                code=WebUIErrorCode.STATE_NOT_FOUND.value,
            ),
        )
    )
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-cancel-error-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    cancel_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=2,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-cancel-error",
                        method="interaction.transform.cancel",
                        payload=_interaction_transform_cancel_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, cancel_helper) == 1
    assert cancel_helper.sent_page_data == []
    result = cast(dict[str, JSONValue], _flush_interaction_timer_response(pump, backend, session)["result"])

    assert result["writeErrors"] == 1
    assert result["lastWriteErrorCode"] == WebUIErrorCode.STATE_NOT_FOUND.value
    assert pump.interaction_transform.controller.transactions == {}


def test_webui_interaction_transform_end_response_includes_preview_error_summary() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_end_preview_error",
            client_key="client.webui_interaction_transform_end_preview_error",
        )
    )
    backend = _FakeInteractionTransformBackend(
        errors=(
            InteractionTransformPreviewError(
                target_id="obj:101",
                property_path="location",
                code=WebUIErrorCode.PROVIDER_FAILED.value,
            ),
        )
    )
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-end-preview-error-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    update_helper = _FakeWebUIHelper((_interaction_transform_event(session=session, seq=2),))
    end_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=3,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-end-preview-error",
                        method="interaction.transform.end",
                        payload=_interaction_transform_end_payload(seq=3, value=(6.0, 6.0, 6.0)),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, update_helper) == 1
    backend.flush_once()
    assert pump.pump_session(session, end_helper) == 1
    assert end_helper.sent_page_data == []
    result = cast(dict[str, JSONValue], _flush_interaction_timer_response(pump, backend, session)["result"])

    assert result["previewErrors"] == 1
    assert result["lastPreviewErrorCode"] == WebUIErrorCode.PROVIDER_FAILED.value
    assert result["writeErrors"] == 0


def test_webui_interaction_transform_clear_session_orphan_cancel_restores_baseline() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_clear",
            client_key="client.webui_interaction_transform_clear",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-clear-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    update_helper = _FakeWebUIHelper((_interaction_transform_event(session=session, seq=2, value=(8.0, 8.0, 8.0)),))

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, update_helper) == 1
    pump.clear_session(session, reason="stale")
    assert backend.restore_writes == []
    backend.flush_once()

    assert [write.value for write in backend.restore_writes] == [(1.0, 2.0, 3.0)]
    assert pump.interaction_transform.controller.transactions == {}
    assert pump.interaction_transform.controller.latest_values == {}


def test_webui_interaction_transform_timeout_orphan_cancel_restores_baseline() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_timeout",
            client_key="client.webui_interaction_transform_timeout",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-timeout-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert backend.flush_once() == 0.25
    assert pump.interaction_transform.controller.transactions
    transaction = next(iter(pump.interaction_transform.controller.transactions.values()))
    transaction.last_activity_monotonic -= 10.0
    assert backend.flush_once() is None

    assert [write.value for write in backend.restore_writes] == [(1.0, 2.0, 3.0)]
    assert pump.interaction_transform.controller.transactions == {}


def test_webui_interaction_transform_bridge_dispose_orphan_cancel_restores_baseline() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_dispose",
            client_key="client.webui_interaction_transform_dispose",
        )
    )
    client_context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    bridge = create_webui_bridge(client_context)
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-dispose-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    try:
        assert pump.pump_session(session, begin_helper) == 1
        bridge.dispose()
    finally:
        client_context.unregister()

    assert backend.restore_writes == []
    backend.flush_once()
    assert [write.value for write in backend.restore_writes] == [(1.0, 2.0, 3.0)]
    assert pump.interaction_transform.controller.transactions == {}


def test_webui_interaction_transform_global_flush_restores_before_backend_teardown() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_global_flush",
            client_key="client.webui_interaction_transform_global_flush",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-global-flush-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    cancel_all_interaction_transform_transactions(flush=True)

    assert [write.value for write in backend.restore_writes] == [(1.0, 2.0, 3.0)]
    assert pump.interaction_transform.controller.transactions == {}


def test_webui_interaction_transform_begin_accepts_trusted_local_document() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_trusted_local",
            client_key="client.webui_interaction_transform_trusted_local",
        )
    )
    backend = _FakeInteractionTransformBackend()
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-trusted-local",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    pump = _webui_pump_with_interaction_backend(store, backend)
    assert pump.pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    result = cast(dict[str, JSONValue], response["result"])
    assert response["ok"] is True
    assert result["targetCount"] == 1
    cancel_all_interaction_transform_transactions(flush=True)


def test_webui_interaction_transform_begin_requires_backend() -> None:
    discard_interaction_transform_backend()
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_backend",
            client_key="client.webui_interaction_transform_backend",
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-backend",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
    error = cast(dict[str, JSONValue], _decode_last_webui_response(helper)["error"])
    assert error["code"] == WebUIErrorCode.BRIDGE_NOT_READY.value


def test_webui_interaction_transform_begin_starts_ledger() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_begin",
            client_key="client.webui_interaction_transform_begin",
        )
    )
    backend = _FakeInteractionTransformBackend()
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert _webui_pump_with_interaction_backend(store, backend).pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    result = cast(dict[str, JSONValue], response["result"])

    assert response["ok"] is True
    assert result["interactionId"] == "itx_1"
    assert result["targetCount"] == 1


def test_webui_interaction_transform_begin_rejects_concurrent_same_target() -> None:
    store = WebSessionStore()
    first = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_conflict",
            client_key="client.webui_interaction_transform_conflict.first",
        )
    )
    second = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_conflict",
            client_key="client.webui_interaction_transform_conflict.second",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    first_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=first,
                        request_id="request-interaction-transform-conflict-first",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=first.surface_id,
            ),
        )
    )
    second_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=second,
                        request_id="request-interaction-transform-conflict-second",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(interaction_id="itx_2"),
                    )
                ),
                surface_id=second.surface_id,
            ),
        )
    )

    assert pump.pump_session(first, first_helper) == 1
    assert pump.pump_session(second, second_helper) == 1
    second_response = _decode_last_webui_response(second_helper)
    second_error = cast(dict[str, JSONValue], second_response["error"])

    assert second_error["code"] == WebUIErrorCode.INTERACTION_CONFLICT.value


def test_webui_interaction_transform_update_flushes_only_latest_seq() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_latest",
            client_key="client.webui_interaction_transform_latest",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-latest-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    updates_helper = _FakeWebUIHelper(
        (
            _interaction_transform_event(session=session, seq=2, value=(2.0, 2.0, 2.0)),
            _interaction_transform_event(session=session, seq=3, value=(3.0, 3.0, 3.0)),
            _interaction_transform_event(session=session, seq=4, payload_seq=2, value=(9.0, 9.0, 9.0)),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, updates_helper) == 2
    assert len(backend.timer_callbacks) == 1
    assert backend.writes == []
    backend.flush_once()

    assert [write.value for write in backend.writes] == [(3.0, 3.0, 3.0)]


def test_webui_interaction_transform_preview_smoothing_eases_toward_goal() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_smoothing",
            client_key="client.webui_interaction_transform_smoothing",
        )
    )
    backend = _FakeInteractionTransformBackend(smoothing_tau_seconds=0.03)
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-smoothing-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    updates_helper = _FakeWebUIHelper((_interaction_transform_event(session=session, seq=2, value=(5.0, 2.0, 3.0)),))

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, updates_helper) == 1
    backend.flush_once()

    # First eased write starts from the begin baseline (1.0) and lands strictly
    # short of the arrival goal (5.0).
    assert len(backend.writes) == 1
    assert 1.0 < backend.writes[0].value[0] < 5.0
    assert backend.writes[0].value[1:] == (2.0, 3.0)

    # Repeated beats converge onto the goal exactly, then stop writing.
    for _ in range(200):
        backend.flush_once()
    assert backend.writes[-1].value == (5.0, 2.0, 3.0)
    settled_write_count = len(backend.writes)
    backend.flush_once()
    assert len(backend.writes) == settled_write_count


def test_webui_interaction_transform_update_event_kind_routes_to_controller() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_event_kind",
            client_key="client.webui_interaction_transform_event_kind",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-event-kind-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    updates_helper = _FakeWebUIHelper(
        (
            _interaction_transform_event(
                session=session,
                seq=2,
                value=(2.0, 2.0, 2.0),
                kind="latest",
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, updates_helper) == 1
    assert [write.value for write in backend.writes] == [(2.0, 2.0, 2.0)]
    backend.flush_once()

    assert [write.value for write in backend.writes] == [(2.0, 2.0, 2.0)]


def test_webui_interaction_transform_direct_updates_keep_latest_seq_per_pump() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_direct_latest",
            client_key="client.webui_interaction_transform_direct_latest",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-direct-latest-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    updates_helper = _FakeWebUIHelper(
        (
            _interaction_transform_event(
                session=session,
                seq=2,
                value=(2.0, 0.0, 0.0),
                kind="latest",
            ),
            _interaction_transform_event(
                session=session,
                seq=4,
                value=(4.0, 0.0, 0.0),
                kind="latest",
            ),
            _interaction_transform_event(
                session=session,
                seq=5,
                payload_seq=3,
                value=(3.0, 0.0, 0.0),
                kind="latest",
            ),
        )
    )

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, updates_helper) == 1

    assert [write.value for write in backend.writes] == [(4.0, 0.0, 0.0)]


def test_webui_interaction_transform_update_limit_keeps_latest_overflow() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_overflow",
            client_key="client.webui_interaction_transform_overflow",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-overflow-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    update_events = tuple(
        _interaction_transform_event(
            session=session,
            seq=index,
            value=(float(index), 0.0, 0.0),
        )
        for index in range(2, MAX_INTERACTION_TRANSFORM_UPDATES_PER_PUMP + 4)
    )
    updates_helper = _FakeWebUIHelper(update_events)

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, updates_helper) == MAX_INTERACTION_TRANSFORM_UPDATES_PER_PUMP + 1
    backend.flush_once()

    assert [write.value for write in backend.writes] == [
        (float(MAX_INTERACTION_TRANSFORM_UPDATES_PER_PUMP + 3), 0.0, 0.0)
    ]


def test_webui_interaction_transform_begin_requires_timer_registration() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_timer",
            client_key="client.webui_interaction_transform_timer",
        )
    )
    backend = _FakeInteractionTransformBackend(timer_error=RuntimeError("timer unavailable"))
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-timer-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, begin_helper) == 1
    error = cast(dict[str, JSONValue], _decode_last_webui_response(begin_helper)["error"])

    assert backend.timer_callbacks == []
    assert error["code"] == WebUIErrorCode.PROVIDER_FAILED.value
    assert pump.interaction_transform.controller.transactions == {}


def test_webui_interaction_transform_reregisters_missing_timer() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_timer_missing",
            client_key="client.webui_interaction_transform_timer_missing",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-timer-missing-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    update_helper = _FakeWebUIHelper((_interaction_transform_event(session=session, seq=2),))

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.interaction_transform.controller.timer_requested is True
    backend.registered_timer_callbacks.clear()
    assert pump.pump_session(session, update_helper) == 1

    assert backend.is_preview_timer_registered(pump.interaction_transform.controller.flush_preview_values)


def test_webui_interaction_transform_flush_without_backend_clears_pending_preview() -> None:
    discard_interaction_transform_backend()
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_missing_backend",
            client_key="client.webui_interaction_transform_missing_backend",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-missing-backend-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    update_helper = _FakeWebUIHelper((_interaction_transform_event(session=session, seq=2),))

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, update_helper) == 1
    controller = pump.interaction_transform.controller
    controller.backend = None
    assert math.isclose(backend.flush_once() or 0.0, 1.0 / 60.0)

    assert backend.writes == []
    assert controller.latest_values == {}


def test_webui_interaction_transform_slow_preview_adapts_timer_interval() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_adaptive",
            client_key="client.webui_interaction_transform_adaptive",
        )
    )
    backend = _FakeInteractionTransformBackend(preview_delay_seconds=0.02)
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-adaptive-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    update_helper = _FakeWebUIHelper((_interaction_transform_event(session=session, seq=2),))

    assert pump.pump_session(session, begin_helper) == 1
    assert pump.pump_session(session, update_helper) == 1
    next_interval = backend.flush_once()

    assert next_interval is not None
    assert next_interval > (1.0 / 60.0)
    assert pump.interaction_transform.controller.adaptive_preview_interval_seconds == next_interval


def test_webui_interaction_transform_requests_reject_non_local_and_stale_documents() -> None:
    remote_store = WebSessionStore()
    remote = remote_store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_remote",
            client_key="client.webui_interaction_transform_remote",
            source=WebSourceInfo(kind=WebSourceKind.REMOTE_URL, value="https://example.test/index.html"),
        )
    )
    remote_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=remote,
                        request_id="request-interaction-transform-remote",
                        method="interaction.transform.begin",
                    )
                ),
                surface_id=remote.surface_id,
            ),
        )
    )

    assert (
        WebUIEventPump(session_store=remote_store, host_port=FakeWebSessionHostPort()).pump_session(
            remote, remote_helper
        )
        == 1
    )
    remote_error = cast(dict[str, JSONValue], _decode_last_webui_response(remote_helper)["error"])
    assert remote_error["code"] == WebUIErrorCode.ORIGIN_NOT_ALLOWED.value

    stale_store = WebSessionStore()
    stale = stale_store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_stale",
            client_key="client.webui_interaction_transform_stale",
        )
    )
    stale_request = _interaction_transform_request(
        session=stale,
        request_id="request-interaction-transform-stale",
        method="interaction.transform.begin",
    )
    stale_request["documentId"] = "document.stale"
    stale_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(stale_request),
                surface_id=stale.surface_id,
            ),
        )
    )

    assert (
        WebUIEventPump(session_store=stale_store, host_port=FakeWebSessionHostPort()).pump_session(stale, stale_helper)
        == 1
    )
    stale_error = cast(dict[str, JSONValue], _decode_last_webui_response(stale_helper)["error"])
    assert stale_error["code"] == WebUIErrorCode.SESSION_CLOSED.value


def test_webui_interaction_transform_requests_use_request_budget() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_budget",
            client_key="client.webui_interaction_transform_budget",
        )
    )
    events = tuple(
        WebUIHelperEvent(
            sequence=index,
            kind="ordered",
            payload=encode_base64_json(
                _interaction_transform_request(
                    session=session,
                    request_id=f"request-interaction-transform-budget-{index}",
                    method="interaction.transform.begin",
                    payload=_interaction_transform_begin_payload(interaction_id=f"itx_{index}"),
                )
            ),
            surface_id=session.surface_id,
        )
        for index in range(RATE_LIMIT_PER_WINDOW + 1)
    )
    helper = _FakeWebUIHelper(events)

    assert (
        WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
        == RATE_LIMIT_PER_WINDOW + 1
    )
    first_response = _decode_webui_response_data(helper.sent_page_data[0][1])
    last_response = _decode_last_webui_response(helper)
    first_error = cast(dict[str, JSONValue], first_response["error"])
    last_error = cast(dict[str, JSONValue], last_response["error"])

    assert first_error["code"] == WebUIErrorCode.BRIDGE_NOT_READY.value
    assert last_error["code"] == WebUIErrorCode.RATE_LIMITED.value


def test_webui_interaction_transform_unsupported_request_uses_interaction_response_route() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_route",
            client_key="client.webui_interaction_transform_route",
        )
    )
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-unsupported",
                        method="interaction.transform.unsupported",
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert response["channel"] == "interaction"
    assert response["method"] == "interaction.transform.unsupported"
    assert error["code"] == WebUIErrorCode.INVALID_MESSAGE.value


def test_webui_interaction_transform_update_is_event_without_response_or_snapshot_mutation() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_update",
            client_key="client.webui_interaction_transform_update",
        )
    )
    backend = _FakeInteractionTransformBackend()
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-interaction-transform-update-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, begin_helper) == 1
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=2,
                kind="ordered",
                payload=encode_base64_json(_valid_interaction_transform_update(session=session)),
                surface_id=session.surface_id,
            ),
        )
    )

    assert pump.pump_session(session, helper) == 1
    updated = store.get_session(session.session_id)

    assert helper.sent_page_data == []
    assert updated is not None
    assert updated.document_metrics is None
    assert updated.hit_snapshot is None
    assert updated.drag_snapshot is None


@pytest.mark.parametrize(
    ("current_url", "document_id"),
    (
        ("file:///tmp/other.html?tab=settings", None),
        ("file:///tmp/index.html?tab=settings", "document.stale"),
    ),
)
def test_webui_interaction_transform_update_rejects_untrusted_or_stale_documents(
    current_url: str,
    document_id: str | None,
) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_update_rejected",
            client_key="client.webui_interaction_transform_update_rejected",
        )
    )
    session = store.update_browser_state(session.session_id, current_url=current_url)
    update = _valid_interaction_transform_update(session=session)
    update["documentId"] = document_id or session.document_id
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(update),
                surface_id=session.surface_id,
            ),
        )
    )

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 0
    updated = store.get_session(session.session_id)

    assert helper.sent_page_data == []
    assert updated is not None
    assert updated.document_metrics is None
    assert updated.hit_snapshot is None
    assert updated.drag_snapshot is None


def test_webui_interaction_transform_update_does_not_consume_request_budget() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_interaction_transform_update_budget",
            client_key="client.webui_interaction_transform_update_budget",
        )
    )
    updates = tuple(
        WebUIHelperEvent(
            sequence=index,
            kind="ordered",
            payload=encode_base64_json(_valid_interaction_transform_update(session=session)),
            surface_id=session.surface_id,
        )
        for index in range(1, RATE_LIMIT_PER_WINDOW + 2)
    )
    request = WebUIHelperEvent(
        sequence=RATE_LIMIT_PER_WINDOW + 2,
        kind="ordered",
        payload=encode_base64_json(
            _interaction_transform_request(
                session=session,
                request_id="request-interaction-transform-after-updates",
                method="interaction.transform.begin",
            )
        ),
        surface_id=session.surface_id,
    )
    helper = _FakeWebUIHelper((*updates, request))

    assert WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper) == 1
    response = _decode_last_webui_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert error["code"] == WebUIErrorCode.INVALID_PARAMS.value


def test_interaction_transform_update_parser_is_separate_from_hit_drag_snapshot_update() -> None:
    update = parse_interaction_transform_update(_valid_interaction_transform_update(), operation_key="test-operation")

    assert update.session_id == "session.main"
    assert update.document_id == "document.main"
    assert update.payload == _interaction_transform_update_payload()


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("protocolVersion", 2),
        ("messageType", "request"),
        ("channel", "action"),
        ("method", "interaction.update"),
    ),
)
def test_interaction_transform_update_rejects_unsupported_envelope(field: str, value: JSONValue) -> None:
    message = _valid_interaction_transform_update()
    message[field] = value

    with pytest.raises(WebUIProtocolError) as exc_info:
        parse_interaction_transform_update(message, operation_key="test-operation")
    assert exc_info.value.code == WebUIErrorCode.INVALID_MESSAGE


def test_webui_interaction_transform_rotation_and_rotation_euler_share_lock() -> None:
    store = WebSessionStore()
    first = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.rotation_lock",
            client_key="client.rotation_lock.first",
        )
    )
    second = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.rotation_lock",
            client_key="client.rotation_lock.second",
        )
    )
    backend = _FakeInteractionTransformBackend(
        baselines={
            ("obj:101", "rotation"): (0.1, 0.2, 0.3),
            ("obj:101", "rotation_euler"): (0.1, 0.2, 0.3),
        }
    )
    pump = _webui_pump_with_interaction_backend(store, backend)
    combined = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=first,
                        request_id="request-rotation-combined",
                        method="interaction.transform.begin",
                        payload={
                            "interactionId": "itx_combined",
                            "targets": [
                                {"targetId": "obj:101", "propertyPath": "rotation"},
                                {"targetId": "obj:101", "propertyPath": "rotation_euler"},
                            ],
                        },
                    )
                ),
                surface_id=first.surface_id,
            ),
        )
    )
    assert pump.pump_session(first, combined) == 1
    combined_error = cast(dict[str, JSONValue], _decode_last_webui_response(combined)["error"])
    assert combined_error["code"] == WebUIErrorCode.INVALID_PARAMS.value

    first_begin = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=2,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=first,
                        request_id="request-rotation-first",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(
                            interaction_id="itx_rot",
                            property_path="rotation",
                        ),
                    )
                ),
                surface_id=first.surface_id,
            ),
        )
    )
    second_begin = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=second,
                        request_id="request-rotation-second",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(
                            interaction_id="itx_euler",
                            property_path="rotation_euler",
                        ),
                    )
                ),
                surface_id=second.surface_id,
            ),
        )
    )
    assert pump.pump_session(first, first_begin) == 1
    assert _decode_last_webui_response(first_begin)["ok"] is True
    assert pump.pump_session(second, second_begin) == 1
    conflict_error = cast(dict[str, JSONValue], _decode_last_webui_response(second_begin)["error"])
    assert conflict_error["code"] == WebUIErrorCode.INTERACTION_CONFLICT.value


def test_webui_interaction_transform_external_mode_change_terminates_without_rollback() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.rotation_mode_switch",
            client_key="client.rotation_mode_switch",
        )
    )
    backend = _FakeInteractionTransformBackend(
        baselines={("obj:101", "rotation"): (0.1, 0.2, 0.3)},
        rotation_baselines={
            ("obj:101", "rotation"): InteractionTransformRotationBaseline(
                rotation_mode="QUATERNION",
                raw_value=(1.0, 0.0, 0.0, 0.0),
            )
        },
    )
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin_helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _interaction_transform_request(
                        session=session,
                        request_id="request-rotation-mode-begin",
                        method="interaction.transform.begin",
                        payload=_interaction_transform_begin_payload(property_path="rotation"),
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )
    assert pump.pump_session(session, begin_helper) == 1
    assert pump.interaction_transform.controller.transactions

    backend.stale_targets.add(("obj:101", "rotation"))
    assert backend.flush_once() is None

    assert backend.restore_writes == []
    assert pump.interaction_transform.controller.transactions == {}
    assert pump.interaction_transform.controller.locks == {}
    assert len(pump.interaction_transform.pop_pending_state_reconciles()) == 1
