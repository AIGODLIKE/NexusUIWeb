"""Operation identity remains distinct when a page reuses an interaction name."""

from __future__ import annotations

import pytest

from nexus_web.contracts.json import JSONValue
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.protocol_base import decode_base64_json, encode_base64_json
from qa.tests.runtime.webui._protocol_fakes import WebSessionStore, _FakeWebUIHelper, _webui_session_request
from qa.tests.runtime.webui.interaction._interaction_fakes import (
    _FakeInteractionTransformBackend,
    _interaction_transform_begin_payload,
    _interaction_transform_cancel_payload,
    _interaction_transform_request,
    _interaction_transform_update_payload,
    _valid_interaction_transform_update,
    _webui_pump_with_interaction_backend,
)


@pytest.mark.parametrize("deferred", [False, True])
def test_reused_name_rejects_old_operation_updates_and_finalization(deferred: bool) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(_webui_session_request(plugin_id="plugin.op", client_key="client.op"))
    backend = _FakeInteractionTransformBackend({("obj:101", "location"): (0.0, 0.0, 0.0)})
    pump = _webui_pump_with_interaction_backend(store, backend)

    def request(method: str, payload: JSONValue, key: str) -> WebUIHelperEvent:
        return WebUIHelperEvent(
            sequence=1,
            kind="ordered",
            surface_id=session.surface_id,
            coalesce_key=key,
            payload=encode_base64_json(
                _interaction_transform_request(
                    session=session, request_id=key + method, method="interaction.transform." + method, payload=payload
                )
            ),
        )

    def send(*events: WebUIHelperEvent) -> None:
        pump.pump_session(session, _FakeWebUIHelper(events))

    send(request("begin", _interaction_transform_begin_payload(), "old"))
    send(request("cancel", _interaction_transform_cancel_payload(), "old"))
    backend.flush_once()
    assert not pump.interaction_transform.controller.transactions
    send(request("begin", _interaction_transform_begin_payload(), "new"))

    def update(seq: int, key: str, value: float) -> WebUIHelperEvent:
        return WebUIHelperEvent(
            sequence=seq,
            kind="latest",
            surface_id=session.surface_id,
            coalesce_key=key,
            payload=encode_base64_json(
                _valid_interaction_transform_update(
                    session, payload=_interaction_transform_update_payload(seq=seq, value=(value, value, value))
                )
            ),
        )

    if deferred:
        pump.interaction_transform.updates_remaining = 0
        for event in (update(999, "old", 99.0), update(1, "new", 2.0)):
            assert not pump.interaction_transform.handle_update(
                session=session,
                value=decode_base64_json(event.payload),
                trusted_document=True,
                operation_key=event.coalesce_key,
            )
        assert pump.interaction_transform.flush_deferred_updates(session=session) == 1
    else:
        send(update(999, "old", 99.0), update(1, "new", 2.0))
    backend.flush_once()
    assert backend.writes[-1].value == (2.0,) * 3
    send(request("cancel", _interaction_transform_cancel_payload(), "old"))
    backend.flush_once()
    assert len(pump.interaction_transform.controller.transactions) == 1
    send(request("cancel", _interaction_transform_cancel_payload(), "new"))
    backend.flush_once()
    assert not pump.interaction_transform.controller.transactions
    assert backend.restore_writes[-1].value == (0.0,) * 3
