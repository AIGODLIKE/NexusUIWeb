from __future__ import annotations

from typing import cast

import pytest

from nexus_web.contracts.session import WebSessionInfo
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.session.webui.interaction import WebUIInteractionTransformPump
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.interaction.snapshot import (
    parse_interaction_update,
)
from nexus_web.runtime.webui.interaction.transform_controller import (
    WebUIInteractionTransformController,
)
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    WebUIProtocolError,
    encode_base64_json,
)
from qa.tests.runtime._webui_fixtures import (
    _FakeInteractionTransformBackend,
    _interaction_transform_begin_payload,
    _interaction_transform_cancel_payload,
    _interaction_transform_end_payload,
    _interaction_transform_request,
    _interaction_transform_update_payload,
)
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _decode_last_webui_response,
    _FakeWebUIHelper,
)
from qa.tests.runtime.webui._session_host_port_fake import FakeWebSessionHostPort


def _valid_interaction_update() -> dict[str, JSONValue]:
    return {
        "protocolVersion": 1,
        "messageType": "event",
        "channel": "interaction",
        "method": "interaction.update",
        "layoutGeneration": 0,
        "sessionId": "session.main",
        "documentId": "document.main",
        "documentMetrics": {
            "cssWidth": 640,
            "cssHeight": 480,
            "deviceScaleFactor": 2.0,
            "viewportVersion": 7,
        },
        "hitSnapshot": {
            "version": 7,
            "surfaceSize": {"width": 640, "height": 480},
            "shapes": [
                _rect_shape(),
                _path_shape([[0.0, 0.0], [1.0, 0.0], [0.5, 1.0]]),
            ],
        },
        "dragSnapshot": {
            "version": 7,
            "surfaceSize": {"width": 640, "height": 480},
            "dragRects": [_drag_rect()],
            "noDragRects": [{"x": 12.0, "y": 16.0, "width": 24.0, "height": 32.0}],
        },
    }


def _valid_interaction_transform_update(
    session: WebSessionInfo | None = None,
    *,
    payload: JSONValue | None = None,
) -> dict[str, JSONValue]:
    session_id = "session.main"
    document_id = "document.main"
    if session is not None:
        assert isinstance(session.document_id, str)
        session_id = session.session_id
        document_id = session.document_id
    return {
        "protocolVersion": 1,
        "messageType": "event",
        "channel": "interaction",
        "method": "interaction.transform.update",
        "sessionId": session_id,
        "documentId": document_id,
        "payload": payload if payload is not None else _interaction_transform_update_payload(),
    }


def _interaction_transform_event(
    *,
    session: WebSessionInfo,
    seq: int,
    payload_seq: int | None = None,
    value: tuple[float, float, float] = (4.0, 5.0, 6.0),
    kind: str = "ordered",
) -> WebUIHelperEvent:
    return WebUIHelperEvent(
        sequence=seq,
        kind=kind,
        payload=encode_base64_json(
            _valid_interaction_transform_update(
                session=session,
                payload=_interaction_transform_update_payload(seq=payload_seq or seq, value=value),
            )
        ),
        surface_id=session.surface_id,
    )


def _webui_pump_with_interaction_backend(
    store: WebSessionStore,
    backend: _FakeInteractionTransformBackend,
) -> WebUIEventPump:
    return WebUIEventPump(
        session_store=store,
        host_port=FakeWebSessionHostPort(),
        interaction_transform=WebUIInteractionTransformPump(
            controller=WebUIInteractionTransformController(backend=backend)
        ),
    )


def _flush_interaction_timer_response(
    pump: WebUIEventPump,
    backend: _FakeInteractionTransformBackend,
    session: WebSessionInfo,
) -> dict[str, JSONValue]:
    backend.flush_once()
    helper = _FakeWebUIHelper(())
    assert pump.pump_session(session, helper) == 1
    response: dict[str, JSONValue] = _decode_last_webui_response(helper)
    return response


def _rect_shape() -> dict[str, JSONValue]:
    return {
        "kind": "rect",
        "x": 0.0,
        "y": 0.0,
        "width": 100.0,
        "height": 50.0,
    }


def _path_shape(points: list[JSONValue]) -> dict[str, JSONValue]:
    return {
        "kind": "path",
        "x": 20.0,
        "y": 30.0,
        "width": 80.0,
        "height": 90.0,
        "points": points,
    }


def _drag_rect() -> dict[str, JSONValue]:
    return {
        "x": 0.0,
        "y": 0.0,
        "width": 120.0,
        "height": 24.0,
    }


def _set_hit_shapes(message: dict[str, JSONValue], shapes: list[JSONValue]) -> None:
    hit_snapshot = cast(dict[str, JSONValue], message["hitSnapshot"])
    hit_snapshot["shapes"] = shapes


def _assert_interaction_error(value: JSONValue, code: WebUIErrorCode) -> None:
    with pytest.raises(WebUIProtocolError) as exc_info:
        parse_interaction_update(value)
    assert exc_info.value.code == code


__all__ = (
    "_FakeInteractionTransformBackend",
    "_assert_interaction_error",
    "_drag_rect",
    "_flush_interaction_timer_response",
    "_interaction_transform_begin_payload",
    "_interaction_transform_cancel_payload",
    "_interaction_transform_end_payload",
    "_interaction_transform_event",
    "_interaction_transform_request",
    "_interaction_transform_update_payload",
    "_path_shape",
    "_rect_shape",
    "_set_hit_shapes",
    "_valid_interaction_transform_update",
    "_valid_interaction_update",
    "_webui_pump_with_interaction_backend",
)
