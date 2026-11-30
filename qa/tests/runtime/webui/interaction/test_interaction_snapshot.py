from __future__ import annotations

import math
from typing import cast

import pytest

from nexus_web.contracts.session import WebSessionRequest
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.contracts.window import WebBackingPixelSize, WebViewportSize, WebWindowRect
from nexus_web.runtime.geometry import WebSessionGeometry
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.web_limits import (
    WEBUI_DRAG_RECT_MAX_COUNT,
    WEBUI_HIT_SHAPE_MAX_COUNT,
    WEBUI_PATH_POINT_MAX_COUNT,
)
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.interaction.snapshot import parse_interaction_update
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    decode_base64_json,
    encode_base64_json,
)
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _FakeWebUIHelper,
)
from qa.tests.runtime.webui._session_host_port_fake import FakeWebSessionHostPort
from qa.tests.runtime.webui.interaction._interaction_fakes import (
    _assert_interaction_error,
    _drag_rect,
    _path_shape,
    _rect_shape,
    _set_hit_shapes,
    _valid_interaction_update,
)


@pytest.mark.parametrize("resizing", [False, True])
def test_webui_interaction_accepts_local_file_document_state_url(resizing: bool) -> None:
    store = WebSessionStore()
    width = 620 if resizing else 640
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_interaction",
            client_key="client.webui_interaction",
            css_viewport_size=WebViewportSize(width, 480),
            pixel_size=WebBackingPixelSize(width, 480),
            rect=WebWindowRect(0, 0, width, 480),
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    session = store.update_browser_state(session.session_id, current_url="file:///tmp/index.html?tab=settings")
    assert session.document_id is not None
    update = _valid_interaction_update()
    update["sessionId"] = session.session_id
    update["documentId"] = session.document_id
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

    def apply_resize_ack(session_id: str) -> None:
        store.update_geometry(
            session_id,
            WebSessionGeometry(
                WebWindowRect(0, 0, 640, 480), WebViewportSize(640, 480), WebBackingPixelSize(640, 480), 1.0
            ),
            requires_new_frame=True,
            message="resized",
        )

    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    if resizing:
        pump.before_page_events = apply_resize_ack
    count = pump.pump_session(session, helper)
    updated = store.get_session(session.session_id)

    if resizing:
        assert count == 0 and updated is not None and updated.hit_snapshot is None
        store.mark_surface_create_requested(session.session_id, "waiting")
        store.mark_surface_created(session.session_id, "created")
        store.mark_first_frame_ready(session.session_id, "drawn")
        store.activate_context(
            session.session_id,
            document_id=session.document_id,
            context_token=f"ctx_test_{session.session_id}",
            url=session.source.value,
            trusted=True,
            helper_epoch=1,
        )
        pump.before_page_events = None
        pump.pump_session(session, helper)
        request = decode_base64_json(helper.sent_page_data[-1][1][0].payload)
        assert isinstance(request, dict) and request["kind"] == "measure_layout"
        update["layoutGeneration"] = request["payload"]
        reply = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=2, kind="latest", payload=encode_base64_json(update), surface_id=session.surface_id
                ),
            )
        )
        count = pump.pump_session(session, reply)
        updated = store.get_session(session.session_id)
    assert count == 1
    assert updated is not None
    assert updated.document_metrics is not None
    assert updated.hit_snapshot is not None
    assert updated.drag_snapshot is not None


@pytest.mark.parametrize(
    ("current_url", "document_id"),
    (
        ("file:///tmp/other.html?tab=settings", None),
        ("file:///tmp/index.html?tab=settings", "stale-document"),
    ),
)
def test_webui_interaction_rejects_untrusted_or_stale_documents(
    current_url: str,
    document_id: str | None,
) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_interaction_rejected",
            client_key="client.webui_interaction_rejected",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    session = store.update_browser_state(session.session_id, current_url=current_url)
    assert session.document_id is not None
    update = _valid_interaction_update()
    update["sessionId"] = session.session_id
    update["documentId"] = document_id or session.document_id
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(update),
                surface_id=session.surface_id,
                context_token=(
                    f"ctx_stale_{session.session_id}" if current_url.startswith("file:///tmp/other.html") else None
                ),
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
    updated = store.get_session(session.session_id)

    assert count == 0
    assert updated is not None
    assert updated.document_metrics is None
    assert updated.hit_snapshot is None
    assert updated.drag_snapshot is None


def test_interaction_update_parses_valid_snapshots() -> None:
    update = parse_interaction_update(_valid_interaction_update())

    assert update.session_id == "session.main"
    assert update.document_id == "document.main"
    assert update.document_metrics.css_width == 640
    assert update.hit_snapshot.surface_size.width == 640
    assert len(update.hit_snapshot.shapes) == 2
    assert update.hit_snapshot.shapes[1].points == ((0.0, 0.0), (1.0, 0.0), (0.5, 1.0))
    assert len(update.drag_snapshot.drag_rects) == 1
    assert len(update.drag_snapshot.no_drag_rects) == 1


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("protocolVersion", 2),
        ("messageType", "request"),
        ("channel", "action"),
        ("method", "action.call"),
    ),
)
def test_interaction_update_rejects_unsupported_envelope(field: str, value: JSONValue) -> None:
    message = _valid_interaction_update()
    message[field] = value

    _assert_interaction_error(message, WebUIErrorCode.INVALID_MESSAGE)


@pytest.mark.parametrize("snapshot_key", ("hitSnapshot", "dragSnapshot"))
def test_interaction_update_rejects_snapshot_size_mismatch(snapshot_key: str) -> None:
    message = _valid_interaction_update()
    snapshot = cast(dict[str, JSONValue], message[snapshot_key])
    snapshot["surfaceSize"] = {"width": 641, "height": 480}

    _assert_interaction_error(message, WebUIErrorCode.INVALID_MESSAGE)


def test_interaction_update_rejects_too_many_hit_shapes() -> None:
    message = _valid_interaction_update()
    _set_hit_shapes(message, [_rect_shape() for _ in range(WEBUI_HIT_SHAPE_MAX_COUNT + 1)])

    _assert_interaction_error(message, WebUIErrorCode.PAYLOAD_TOO_LARGE)


def test_interaction_update_rejects_too_many_drag_rects() -> None:
    message = _valid_interaction_update()
    drag_snapshot = cast(dict[str, JSONValue], message["dragSnapshot"])
    drag_snapshot["dragRects"] = [_drag_rect() for _ in range(WEBUI_DRAG_RECT_MAX_COUNT + 1)]
    drag_snapshot["noDragRects"] = []

    _assert_interaction_error(message, WebUIErrorCode.PAYLOAD_TOO_LARGE)


@pytest.mark.parametrize(
    ("points", "code"),
    (
        ([[0.0, 0.0], [1.0, 0.0]], WebUIErrorCode.INVALID_MESSAGE),
        ([[0.0, 0.0] for _ in range(WEBUI_PATH_POINT_MAX_COUNT + 1)], WebUIErrorCode.PAYLOAD_TOO_LARGE),
        ([[0.0, 0.0], [1.0, 0.0], 0.5], WebUIErrorCode.INVALID_MESSAGE),
        ([[0.0, 0.0], [1.0, 0.0], [1.1, 0.0]], WebUIErrorCode.INVALID_MESSAGE),
    ),
)
def test_interaction_update_rejects_invalid_path_points(points: list[JSONValue], code: WebUIErrorCode) -> None:
    message = _valid_interaction_update()
    _set_hit_shapes(message, [_path_shape(points)])

    _assert_interaction_error(message, code)


def test_interaction_update_rejects_unsupported_hit_shape_kind() -> None:
    message = _valid_interaction_update()
    shape = _rect_shape()
    shape["kind"] = "polygon"
    _set_hit_shapes(message, [shape])

    _assert_interaction_error(message, WebUIErrorCode.INVALID_MESSAGE)


def test_interaction_update_rejects_boolean_integer_field() -> None:
    message = _valid_interaction_update()
    metrics = cast(dict[str, JSONValue], message["documentMetrics"])
    metrics["cssWidth"] = True

    _assert_interaction_error(message, WebUIErrorCode.INVALID_MESSAGE)


def test_interaction_update_rejects_non_finite_number_field() -> None:
    message = _valid_interaction_update()
    metrics = cast(dict[str, JSONValue], message["documentMetrics"])
    metrics["deviceScaleFactor"] = math.inf

    _assert_interaction_error(message, WebUIErrorCode.INVALID_MESSAGE)


@pytest.mark.parametrize(("width", "height", "scale"), [(1550, 1051, 1.2), (1212, 743, 1.1725)])
def test_fractional_viewport_keeps_current_dom_regions(width: int, height: int, scale: float) -> None:
    from nexus_web.runtime.geometry import expected_web_window_pixel_size
    from nexus_web.runtime.session.webui.interaction import handle_web_interaction_update

    store = WebSessionStore()
    view = WebViewportSize(width, height)
    pixels = expected_web_window_pixel_size(view, scale)
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.overlay",
            client_key="client.overlay",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
            css_viewport_size=view,
            pixel_size=pixels,
            rect=WebWindowRect(0, 0, pixels.width, pixels.height),
            scale_factor=scale,
        )
    )
    update = _valid_interaction_update()
    update.update(sessionId=session.session_id, documentId=session.document_id)

    def submit(extra: int, version: int) -> bool:
        size = {"width": width + extra, "height": height + extra}
        update["documentMetrics"] = {
            "cssWidth": width + extra,
            "cssHeight": height + extra,
            "deviceScaleFactor": scale,
            "viewportVersion": version,
        }
        for key in ("hitSnapshot", "dragSnapshot"):
            snapshot = cast(dict[str, JSONValue], update[key])
            snapshot.update(surfaceSize=dict(size), version=version)
        return handle_web_interaction_update(session_store=store, session=session, value=update, trusted_document=True)

    assert submit(1, 2)
    assert not submit(0, 1)
    assert not submit(2, 3)
    current = store.get_session(session.session_id)
    assert current is not None and current.hit_snapshot is not None and current.drag_snapshot is not None
    assert (
        current.hit_snapshot.surface_size
        == current.drag_snapshot.surface_size
        == WebViewportSize(width + 1, height + 1)
    )
