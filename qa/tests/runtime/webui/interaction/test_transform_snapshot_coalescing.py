"""Cumulative previews through host coalescing and finalization barriers."""

from __future__ import annotations

from typing import cast

import pytest

from nexus_web.contracts.json import JSONValue
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.interaction.transform_protocol import parse_interaction_transform_update
from nexus_web.runtime.webui.protocol_base import encode_base64_json
from qa.tests.runtime.webui._protocol_fakes import WebSessionStore, _FakeWebUIHelper, _webui_session_request
from qa.tests.runtime.webui.interaction._interaction_fakes import (
    _FakeInteractionTransformBackend,
    _interaction_transform_request,
    _valid_interaction_transform_update,
    _webui_pump_with_interaction_backend,
)


@pytest.mark.parametrize("deferred", [False, True])
@pytest.mark.parametrize("finish", ["end", "cancel"])
def test_host_keeps_complete_snapshot_and_rejects_late_updates(deferred: bool, finish: str) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(plugin_id="plugin.snapshots", client_key="client.snapshots")
    )
    baselines = {
        ("A", "location"): (0.0, 0.0, 0.0),
        ("A", "scale"): (1.0, 1.0, 1.0),
        ("B", "rotation_euler"): (0.0, 0.0, 0.0),
    }
    targets: list[JSONValue] = [{"targetId": name, "propertyPath": path} for name, path in baselines]
    values: list[JSONValue] = []
    for index, target in enumerate(targets):
        vector: list[JSONValue] = [float(index + 2)] * 3
        values.append({**cast(dict[str, JSONValue], target), "value": vector})
    backend = _FakeInteractionTransformBackend(baselines)
    pump = _webui_pump_with_interaction_backend(store, backend)

    def request(sequence: int, method: str, payload: JSONValue) -> WebUIHelperEvent:
        return WebUIHelperEvent(
            sequence=sequence,
            kind="ordered",
            surface_id=session.surface_id,
            payload=encode_base64_json(
                _interaction_transform_request(
                    session=session,
                    request_id=f"request-{sequence}",
                    method="interaction.transform." + method,
                    payload=payload,
                )
            ),
        )

    assert (
        pump.pump_session(
            session, _FakeWebUIHelper((request(1, "begin", {"interactionId": "itx_1", "targets": targets}),))
        )
        == 1
    )

    def update(seq: int, count: int = 3) -> dict[str, JSONValue]:
        return _valid_interaction_transform_update(
            session, payload={"interactionId": "itx_1", "seq": seq, "pageTimestampMs": 1, "updates": values[:count]}
        )

    if deferred:
        pump.interaction_transform.updates_remaining = 0
        for value in (update(3), update(2, 1)):
            assert not pump.interaction_transform.handle_update(
                session=session, value=value, trusted_document=True, operation_key="test-operation"
            )
        assert pump.interaction_transform.flush_deferred_updates(session=session) == 1
    else:
        events = tuple(
            WebUIHelperEvent(
                sequence=index + 2,
                kind="latest",
                surface_id=session.surface_id,
                payload=encode_base64_json(value),
            )
            for index, value in enumerate((update(1, 1), update(2, 2), update(3)))
        )
        assert pump.pump_session(session, _FakeWebUIHelper(events)) == 1
    backend.flush_once()
    assert {(write.target_id, write.property_path): write.value for write in backend.writes} == {
        key: (float(index + 2),) * 3 for index, key in enumerate(baselines)
    }
    controller = pump.interaction_transform.controller
    assert not controller.handle_update(
        session=session, update=parse_interaction_transform_update(update(2), operation_key="test-operation")
    )
    payload: dict[str, JSONValue] = {"interactionId": "itx_1"}
    if finish == "end":
        payload.update(seq=4, pageTimestampMs=1, updates=values)
    assert pump.pump_session(session, _FakeWebUIHelper((request(10, finish, payload),))) == 1
    assert not controller.handle_update(
        session=session, update=parse_interaction_transform_update(update(99), operation_key="test-operation")
    )
    backend.flush_once()
    assert not controller.transactions and not controller.latest_values and not controller.locks
    writes = backend.commit_writes if finish == "end" else backend.restore_writes
    expected = {key: (float(index + 2),) * 3 for index, key in enumerate(baselines)} if finish == "end" else baselines
    assert {(write.target_id, write.property_path): write.value for write in writes} == expected
    assert not controller.handle_update(
        session=session, update=parse_interaction_transform_update(update(100), operation_key="test-operation")
    )


@pytest.mark.parametrize("invalid", ["protocol", "payload"])
def test_invalid_snapshot_cannot_replace_a_valid_pending_preview(invalid: str) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(_webui_session_request(plugin_id="plugin.valid", client_key="client.valid"))
    backend = _FakeInteractionTransformBackend({("obj:101", "location"): (0.0, 0.0, 0.0)})
    pump = _webui_pump_with_interaction_backend(store, backend)
    begin = WebUIHelperEvent(
        sequence=1,
        kind="ordered",
        surface_id=session.surface_id,
        payload=encode_base64_json(
            _interaction_transform_request(
                session=session,
                request_id="begin",
                method="interaction.transform.begin",
                payload={"interactionId": "itx_1", "targets": [{"targetId": "obj:101", "propertyPath": "location"}]},
            )
        ),
    )
    assert pump.pump_session(session, _FakeWebUIHelper((begin,))) == 1
    good = _valid_interaction_transform_update(session)
    bad = _valid_interaction_transform_update(
        session,
        payload={
            "interactionId": "itx_1",
            "seq": 999,
            "pageTimestampMs": 1,
            "updates": [{"targetId": "obj:101", "propertyPath": "location", "value": [99, 99, 99]}],
        },
    )
    if invalid == "protocol":
        bad["protocolVersion"] = 999
    else:
        bad["payload"] = {"interactionId": "itx_1", "seq": 999, "pageTimestampMs": 1, "updates": []}
    events = tuple(
        WebUIHelperEvent(
            sequence=index + 2,
            kind="latest",
            surface_id=session.surface_id,
            payload=encode_base64_json(value),
        )
        for index, value in enumerate((good, bad))
    )
    assert pump.pump_session(session, _FakeWebUIHelper(events)) == 1
    backend.flush_once()
    assert backend.writes[-1].value == (4.0, 5.0, 6.0)
