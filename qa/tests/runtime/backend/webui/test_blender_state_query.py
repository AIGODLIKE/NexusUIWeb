from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from typing import cast

import pytest

from nexus_web.backend import environment as backend_environment
from nexus_web.backend.webui.actions import BLENDER_OBJECT_SELECT_ACTION
from nexus_web.backend.webui.state import watchers as webui_state_watchers
from nexus_web.backend.webui.state.common import (
    BLENDER_ACTIVE_OBJECT_STATE_KEY,
    BLENDER_OBJECT_STATE_KEY,
    BLENDER_OBJECTS_STATE_KEY,
    BLENDER_SELECTION_STATE_KEY,
)
from nexus_web.backend.webui.state.context import BlenderStatePollTarget
from nexus_web.contracts.json import JSONValue
from nexus_web.host import webui_state as host_webui_state
from nexus_web.host.session_port import BlenderWebSessionHostPort
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.session.webui.interaction import WebUIInteractionTransformPump
from nexus_web.runtime.webui.interaction.transform_controller import (
    INTERACTION_TRANSFORM_TIMEOUT_SECONDS,
    WebUIInteractionTransformController,
)
from nexus_web.runtime.webui.protocol import WebUIStateRequest, encode_response
from nexus_web.runtime.webui.protocol_base import (
    WebUIErrorCode,
    WebUIProtocolError,
)
from nexus_web.runtime.webui.session_identity import connection_identity_matches
from nexus_web.runtime.webui.state.registry import (
    describe_state,
    discard_builtin_state_providers,
    get_state_snapshot,
)
from nexus_web.runtime.webui.state.scheduler import WebUIStateScheduler
from nexus_web.runtime.webui.state.types import StateReconcileRequest
from qa.tests.runtime._webui_fixtures import (
    _decode_host_message_batch,
    _decode_last_webui_response,
    _decode_webui_response_data,
    _FakeInteractionTransformBackend,
    _interaction_transform_begin_payload,
    _interaction_transform_cancel_payload,
    _interaction_transform_end_payload,
    _interaction_transform_request,
)
from qa.tests.runtime.backend.webui._blender_state_fixtures import (
    Object,
    Scene,
    _create_web_session,
    _dispatch_builtin_action,
    _fake_bpy,
    _FakeDepsgraph,
    _FakeDepsgraphUpdate,
    _FakeObject,
    _FakeWebUIHelper,
    _install_fake_blender_state,
    _MutableClock,
    _query,
    _snapshot_from_message,
    _snapshot_item,
    _state_request,
    _subscribed_transform_pump,
    _web_session,
    _webui_message_event,
)


def test_blender_object_missing_initial_id_is_state_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)

    with pytest.raises(WebUIProtocolError) as exc:
        get_state_snapshot(
            "blender.object",
            _query(id="obj:999"),
            plugin_id="plugin.blender_missing",
            client_key="client.blender_missing",
            origin="local",
            window_key="main",
        )

    assert exc.value.code is WebUIErrorCode.STATE_NOT_FOUND


def test_blender_object_missing_initial_subscribe_rejects(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_missing_subscribe",
        client_key="client.blender_missing_subscribe",
    )
    document_id = session.document_id
    assert document_id is not None
    scheduler = WebUIStateScheduler()

    response, initial_messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=WebUIStateRequest(
            request_id="request.subscribe.missing",
            session_id=session.session_id,
            document_id=document_id,
            method="state.subscribe",
            key="blender.object",
            query=_query(id="obj:999", fields=["id", "type"]),
            subscription_id=None,
        ),
    )

    assert initial_messages == ()
    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.STATE_NOT_FOUND.value


def test_blender_object_batch_ids_projects_nested_items(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)

    described = describe_state(
        "blender.object",
        plugin_id="plugin.blender_batch",
        client_key="client.blender_batch",
    )
    state = cast(dict[str, JSONValue], cast(list[JSONValue], described["states"])[0])
    query_info = cast(dict[str, JSONValue], state["query"])
    assert query_info["parameters"] == ["id", "ids", "sceneId", "viewLayerId"]
    assert query_info["requiredAny"] == ["id", "ids"]

    with_requested_name = get_state_snapshot(
        "blender.object",
        _query(ids=["obj:101", "obj:102", "obj:999"], fields=["id", "name", "type"]),
        plugin_id="plugin.blender_batch",
        client_key="client.blender_batch",
        origin="local",
        window_key="main",
    )

    named_item = cast(dict[str, JSONValue], with_requested_name.snapshot["item"])
    named_items = cast(list[JSONValue], named_item["items"])
    assert named_items == [
        {"id": "obj:101", "name": "Cube", "type": "MESH"},
        {"id": "obj:102", "name": "Key Light", "type": "LIGHT"},
    ]
    assert named_item["ids"] == ["obj:101", "obj:102"]
    assert named_item["missingIds"] == ["obj:999"]

    with_name = get_state_snapshot(
        "blender.object",
        _query(ids=["obj:101"], fields=["id", "name", "type"]),
        plugin_id="plugin.blender_batch",
        client_key="client.blender_batch",
        origin="local",
        window_key="main",
    )

    named_item = cast(dict[str, JSONValue], with_name.snapshot["item"])
    named_items = cast(list[JSONValue], named_item["items"])
    assert named_items == [{"id": "obj:101", "name": "Cube", "type": "MESH"}]


def test_blender_object_subscription_deleted_target_pushes_null(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_subscription",
        client_key="client.blender_subscription",
    )
    document_id = session.document_id
    assert document_id is not None
    scheduler = WebUIStateScheduler()

    response, initial_messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=WebUIStateRequest(
            request_id="request.subscribe",
            session_id=session.session_id,
            document_id=document_id,
            method="state.subscribe",
            key="blender.object",
            query=_query(id="obj:101", fields=["id", "type"]),
            subscription_id=None,
        ),
    )

    assert response.error is None
    assert initial_messages[0].kind == "state.snapshot"
    fake.data.objects.clear()
    fake.data.scenes[0].view_layers[0].objects.values.clear()
    assert scheduler.invalidate_state_key(key="blender.object") == 1
    refreshed = scheduler.flush_session(session=session)

    assert len(refreshed) == 1
    assert _snapshot_item(refreshed[0]) is None
    scheduler.clear_session(session=session, reason="session_closed")


def test_blender_object_subscription_rejects_too_many_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)
    session = _web_session(plugin_id="plugin.blender_ids_limit", client_key="client.blender_ids_limit")
    scheduler = WebUIStateScheduler()

    response, messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="request.object.ids.limit",
            method="state.subscribe",
            key=BLENDER_OBJECT_STATE_KEY,
            query=_query(ids=[f"obj:{index}" for index in range(1001)]),
        ),
    )

    assert messages == ()
    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.QUERY_TOO_EXPENSIVE.value


def test_blender_object_describe_reports_ids_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)
    description = describe_state(
        BLENDER_OBJECT_STATE_KEY,
        plugin_id="plugin.blender_describe_ids_limit",
        client_key="client.blender_describe_ids_limit",
    )
    states = cast(list[JSONValue], description["states"])
    state = cast(dict[str, JSONValue], states[0])
    query = cast(dict[str, JSONValue], state["query"])

    assert query["maxListLengths"] == {"ids": 1000}


def test_blender_dirty_polling_waits_for_builtin_subscriptions(monkeypatch: pytest.MonkeyPatch) -> None:
    discard_builtin_state_providers()
    monkeypatch.setattr(host_webui_state, "_installed", False)
    fake = _fake_bpy()
    captured_poll: dict[str, Callable[[], bool] | None] = {}
    captured_targets: dict[str, Callable[[], tuple[BlenderStatePollTarget, ...]] | None] = {}

    def capture_watchers(
        mark_dirty: Callable[[tuple[str, ...]], None],
        *,
        poll_targets: Callable[[], tuple[BlenderStatePollTarget, ...]] | None = None,
        should_poll: Callable[[], bool] | None = None,
    ) -> bool:
        del mark_dirty
        captured_poll["should_poll"] = should_poll
        captured_targets["poll_targets"] = poll_targets
        return True

    monkeypatch.setattr(host_webui_state, "install_blender_webui_state_watchers", capture_watchers)
    monkeypatch.setattr(host_webui_state, "register_object_delete_operator", lambda: None)
    monkeypatch.setattr(host_webui_state, "register_interaction_transform_undo_operator", lambda: True)
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: fake)
    host_webui_state.install_web_host_builtin_state_providers()
    should_poll = captured_poll["should_poll"]
    poll_targets = captured_targets["poll_targets"]
    assert should_poll is not None
    assert poll_targets is not None
    assert should_poll() is False

    session = _web_session(
        plugin_id="plugin.blender_dirty_poll",
        client_key="client.blender_dirty_poll",
    )
    document_id = session.document_id
    assert document_id is not None
    scheduler = WebUIStateScheduler()

    response, _messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=WebUIStateRequest(
            request_id="request.subscribe.context",
            session_id=session.session_id,
            document_id=document_id,
            method="state.subscribe",
            key="blender.context",
            query={"sceneId": "scene:11", "viewLayerId": "viewlayer:scene:11:HiddenLayer"},
            subscription_id=None,
        ),
    )

    assert response.error is None
    assert should_poll() is True
    assert any(
        target.query.get("sceneId") == "scene:11"
        and target.query.get("viewLayerId") == "viewlayer:scene:11:HiddenLayer"
        for target in poll_targets()
    )
    scheduler.clear_session(session=session, reason="session_closed")


def test_blender_objects_state_get_narrows_large_response(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    scene = fake.data.scenes[0]
    view_layer_objects = scene.view_layers[0].objects
    large_objects = [
        _FakeObject(
            session_uid=1000 + index,
            name=f"Object {index} " + ("x" * 400),
            type="MESH",
        )
        for index in range(100)
    ]
    fake.data.objects[:] = large_objects
    view_layer_objects.values[:] = large_objects
    view_layer_objects.active = large_objects[0]
    session = _web_session(
        plugin_id="plugin.blender_large_get",
        client_key="client.blender_large_get",
    )
    document_id = session.document_id
    assert document_id is not None
    scheduler = WebUIStateScheduler()

    response, messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=WebUIStateRequest(
            request_id="request.get.large",
            session_id=session.session_id,
            document_id=document_id,
            method="state.get",
            key="blender.objects",
            query=_query(fields=["id", "name", "type"], limit=100),
            subscription_id=None,
        ),
    )

    assert messages == ()
    assert response.error is None
    encode_response(response)
    result = cast(dict[str, JSONValue], response.result)
    snapshot = cast(dict[str, JSONValue], result["snapshot"])
    items = cast(list[JSONValue], snapshot["items"])
    assert snapshot["truncated"] is True
    assert cast(dict[str, JSONValue], items[0]) == {"id": "obj:1000"}


def test_blender_objects_state_get_too_large_returns_payload_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    scene = fake.data.scenes[0]
    huge = _FakeObject(session_uid=3000, name="x" * 40000, type="MESH")
    fake.data.objects[:] = [huge]
    scene.view_layers[0].objects.values[:] = [huge]
    scene.view_layers[0].objects.active = huge
    session = _web_session(
        plugin_id="plugin.blender_too_large_get",
        client_key="client.blender_too_large_get",
    )
    document_id = session.document_id
    assert document_id is not None
    scheduler = WebUIStateScheduler()

    response, messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=WebUIStateRequest(
            request_id="request.get.too_large",
            session_id=session.session_id,
            document_id=document_id,
            method="state.get",
            key="blender.objects",
            query=_query(fields=["name"], limit=1),
            subscription_id=None,
        ),
    )

    assert messages == ()
    assert response.error is not None
    assert response.error["code"] == WebUIErrorCode.PAYLOAD_TOO_LARGE.value


def test_blender_objects_sort_id_uses_session_uid_order(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    low = _FakeObject(session_uid=99, name="Low", type="MESH")
    high = _FakeObject(session_uid=1024, name="High", type="MESH")
    scene = fake.data.scenes[0]
    fake.data.objects[:] = [high, low]
    scene.view_layers[0].objects.values[:] = [high, low]
    scene.view_layers[0].objects.active = low

    snapshot = get_state_snapshot(
        "blender.objects",
        _query(fields=["id"], sort=["id"]),
        plugin_id="plugin.blender_sort_id",
        client_key="client.blender_sort_id",
        origin="local",
        window_key="main",
    )

    items = cast(list[JSONValue], snapshot.snapshot["items"])
    assert [cast(dict[str, JSONValue], item)["id"] for item in items] == ["obj:99", "obj:1024"]


def test_blender_object_select_requires_current_subscription_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_select",
        client_key="client.blender_select",
    )
    scheduler = WebUIStateScheduler()
    response, messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="request.subscribe.objects",
            method="state.subscribe",
            key="blender.objects",
            query=_query(fields=["id", "type", "selected", "active"]),
        ),
    )
    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)
    snapshot = _snapshot_from_message(messages[0])

    action = _dispatch_builtin_action(
        session=session,
        scheduler=scheduler,
        name=BLENDER_OBJECT_SELECT_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECTS_STATE_KEY,
            "canonicalKey": result["canonicalKey"],
            "subscriptionId": result["subscriptionId"],
            "snapshotRevision": snapshot["snapshotRevision"],
        },
    )

    assert action.response.error is None
    assert action.invalidates == ("blender.activeObject", "blender.objects", "blender.selection")
    assert fake.data.objects[0].selected is False
    assert fake.data.objects[1].selected is True
    assert fake.data.scenes[0].view_layers[0].objects.active is fake.data.objects[1]
    scheduler.clear_session(session=session, reason="session_closed")


def test_blender_object_select_rejects_stale_subscription_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_stale_select",
        client_key="client.blender_stale_select",
    )
    scheduler = WebUIStateScheduler()
    response, messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="request.subscribe.objects.stale",
            method="state.subscribe",
            key="blender.objects",
            query=_query(fields=["id", "type", "selected", "active"]),
        ),
    )
    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)
    snapshot = _snapshot_from_message(messages[0])
    # A real projection change must be pushed before the old revision counts
    # as stale: the outward revision only advances with changed content.
    fake.data.objects[0].selected = False
    assert scheduler.invalidate_state_key(key=BLENDER_OBJECTS_STATE_KEY) == 1
    flushed = scheduler.flush_session(session=session)
    assert any(message.kind == "state.snapshot" for message in flushed)

    action = _dispatch_builtin_action(
        session=session,
        scheduler=scheduler,
        name=BLENDER_OBJECT_SELECT_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECTS_STATE_KEY,
            "canonicalKey": result["canonicalKey"],
            "subscriptionId": result["subscriptionId"],
            "snapshotRevision": snapshot["snapshotRevision"],
        },
    )

    assert action.response.error is not None
    assert action.response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
    assert fake.data.objects[0].selected is False
    assert fake.data.objects[1].selected is False
    scheduler.clear_session(session=session, reason="session_closed")


def test_blender_object_select_allows_content_neutral_invalidation(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_neutral_select",
        client_key="client.blender_neutral_select",
    )
    scheduler = WebUIStateScheduler()
    response, messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="request.subscribe.objects.neutral",
            method="state.subscribe",
            key="blender.objects",
            query=_query(fields=["id", "type", "selected", "active"]),
        ),
    )
    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)
    snapshot = _snapshot_from_message(messages[0])
    # Content-neutral invalidation: nothing changed in Blender, so no push
    # happens and the page-held snapshot revision stays valid for guards.
    assert scheduler.invalidate_state_key(key=BLENDER_OBJECTS_STATE_KEY) == 1
    assert scheduler.flush_session(session=session) == ()

    action = _dispatch_builtin_action(
        session=session,
        scheduler=scheduler,
        name=BLENDER_OBJECT_SELECT_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECTS_STATE_KEY,
            "canonicalKey": result["canonicalKey"],
            "subscriptionId": result["subscriptionId"],
            "snapshotRevision": snapshot["snapshotRevision"],
        },
    )

    assert action.response.error is None
    assert fake.data.objects[0].selected is False
    assert fake.data.objects[1].selected is True
    scheduler.clear_session(session=session, reason="session_closed")


def test_blender_depsgraph_dirty_routes_object_transform_narrowly(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[tuple[str, ...]] = []

    def capture_dirty(keys: tuple[str, ...]) -> None:
        captured.append(keys)

    monkeypatch.setattr(
        webui_state_watchers,
        "_depsgraph_state_keys",
        (
            BLENDER_ACTIVE_OBJECT_STATE_KEY,
            BLENDER_OBJECT_STATE_KEY,
            BLENDER_OBJECTS_STATE_KEY,
            BLENDER_SELECTION_STATE_KEY,
        ),
    )
    monkeypatch.setattr(webui_state_watchers, "_dirty_callback", capture_dirty)

    webui_state_watchers._on_blender_depsgraph_dirty(
        None,
        _FakeDepsgraph((_FakeDepsgraphUpdate(Object()),)),
    )
    webui_state_watchers._on_blender_depsgraph_dirty(
        None,
        _FakeDepsgraph((_FakeDepsgraphUpdate(Scene()),)),
    )
    webui_state_watchers._on_blender_depsgraph_dirty(
        None,
        _FakeDepsgraph((_FakeDepsgraphUpdate(Object(), is_updated_geometry=True),)),
    )
    webui_state_watchers._on_blender_depsgraph_dirty(None, _FakeDepsgraph(()))
    webui_state_watchers._on_blender_depsgraph_dirty(None, None)

    assert captured[0] == (BLENDER_ACTIVE_OBJECT_STATE_KEY, BLENDER_OBJECT_STATE_KEY)
    assert (
        captured[1:]
        == [
            (
                BLENDER_ACTIVE_OBJECT_STATE_KEY,
                BLENDER_OBJECT_STATE_KEY,
                BLENDER_OBJECTS_STATE_KEY,
                BLENDER_SELECTION_STATE_KEY,
            )
        ]
        * 4
    )


def test_state_push_rate_limit_keeps_dirty_for_trailing_flush(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    clock = _MutableClock()
    session = _web_session(
        plugin_id="plugin.blender_rate_limit",
        client_key="client.blender_rate_limit",
    )
    scheduler = WebUIStateScheduler(clock=clock.monotonic)
    response, messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="request.subscribe.object.rate",
            method="state.subscribe",
            key=BLENDER_OBJECT_STATE_KEY,
            query=_query(id="obj:101", fields=["id", "location"]),
        ),
    )
    assert response.error is None
    assert _snapshot_from_message(messages[0])["snapshotRevision"] == 1

    fake.data.objects[0].location = (2.0, 2.0, 2.0)
    assert scheduler.invalidate_state_key(key=BLENDER_OBJECT_STATE_KEY) == 1
    first = scheduler.flush_session(session=session)
    assert _snapshot_from_message(first[0])["snapshotRevision"] == 2

    fake.data.objects[0].location = (3.0, 3.0, 3.0)
    assert scheduler.invalidate_state_key(key=BLENDER_OBJECT_STATE_KEY) == 1
    assert scheduler.flush_session(session=session) == ()
    assert scheduler.next_state_flush_delay() == pytest.approx(1.0 / 60.0)

    clock.advance(1.0 / 60.0)
    trailing = scheduler.flush_session(session=session)
    trailing_snapshot = _snapshot_from_message(trailing[0])

    assert trailing_snapshot["snapshotRevision"] == 3
    assert cast(dict[str, JSONValue], trailing_snapshot["item"])["location"] == [3.0, 3.0, 3.0]
    assert scheduler.next_state_flush_delay() is None
    scheduler.clear_session(session=session, reason="session_closed")


def test_blender_transform_owner_echo_delays_until_cancel_reconcile(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)
    store = WebSessionStore()
    session = _create_web_session(
        store,
        plugin_id="plugin.blender_transform_echo",
        client_key="client.blender_transform_echo",
    )
    backend = _FakeInteractionTransformBackend()
    pump = WebUIEventPump(
        session_store=store,
        host_port=BlenderWebSessionHostPort(),
        interaction_transform=WebUIInteractionTransformPump(
            controller=WebUIInteractionTransformController(backend=backend)
        ),
    )
    subscribe = _FakeWebUIHelper(
        (
            _webui_message_event(
                session,
                {
                    "protocolVersion": 1,
                    "messageType": "request",
                    "channel": "state",
                    "method": "state.subscribe",
                    "requestId": "request.transform.echo.subscribe",
                    "sessionId": session.session_id,
                    "documentId": session.document_id,
                    "key": BLENDER_OBJECT_STATE_KEY,
                    "query": _query(id="obj:101", fields=["id", "location"]),
                },
            ),
        )
    )
    assert pump.pump_session(session, subscribe) == 1
    initial_payload = cast(
        dict[str, JSONValue], _decode_host_message_batch(subscribe.sent_page_data[0][1])[0]["payload"]
    )
    initial_snapshot = cast(dict[str, JSONValue], initial_payload["snapshot"])

    begin = _FakeWebUIHelper(
        (
            _webui_message_event(
                session,
                _interaction_transform_request(
                    session=session,
                    request_id="request.transform.echo.begin",
                    method="interaction.transform.begin",
                    payload=_interaction_transform_begin_payload(),
                ),
            ),
        )
    )
    assert pump.pump_session(session, begin) == 1
    assert _decode_last_webui_response(begin)["ok"] is True

    assert pump.state_scheduler.invalidate_state_key(key=BLENDER_OBJECT_STATE_KEY) == 1
    delayed = _FakeWebUIHelper(())
    assert pump.pump_session(session, delayed) == 0
    assert delayed.sent_page_data == []

    cancel = _FakeWebUIHelper(
        (
            _webui_message_event(
                session,
                _interaction_transform_request(
                    session=session,
                    request_id="request.transform.echo.cancel",
                    method="interaction.transform.cancel",
                    payload=_interaction_transform_cancel_payload(),
                ),
            ),
        )
    )
    assert pump.pump_session(session, cancel) == 1
    assert cancel.sent_page_data == []

    still_finalizing = _FakeWebUIHelper(())
    assert pump.pump_session(session, still_finalizing) == 0
    assert still_finalizing.sent_page_data == []

    backend.flush_once()
    reconciled = _FakeWebUIHelper(())
    assert pump.pump_session(session, reconciled) == 2
    response = _decode_webui_response_data(reconciled.sent_page_data[0][1])
    assert response["ok"] is True
    host_message = _decode_host_message_batch(reconciled.sent_page_data[1][1])[0]
    assert not reconciled.sent_page_data[1][1][0].coalesce_key
    payload = cast(dict[str, JSONValue], host_message["payload"])
    snapshot = cast(dict[str, JSONValue], payload["snapshot"])

    assert payload["forceReconcile"] is True
    assert snapshot["snapshotRevision"] == initial_snapshot["snapshotRevision"]
    assert cast(dict[str, JSONValue], snapshot["item"])["location"] == [1.0, 2.0, 3.0]
    pump.clear_session(session)


def test_blender_transform_end_commit_forces_reconcile_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    fake, session, backend, pump, initial_snapshot = _subscribed_transform_pump(
        monkeypatch,
        plugin_id="plugin.blender_transform_end",
        client_key="client.blender_transform_end",
    )
    end = _FakeWebUIHelper(
        (
            _webui_message_event(
                session,
                _interaction_transform_request(
                    session=session,
                    request_id="request.transform.reconcile.end",
                    method="interaction.transform.end",
                    payload=_interaction_transform_end_payload(seq=2, value=(4.0, 5.0, 6.0)),
                ),
            ),
        )
    )
    assert pump.pump_session(session, end) == 1
    assert end.sent_page_data == []

    # The commit executes on the controller timer beat; the authoritative
    # write lands in the fake scene store before the reconcile flushes.
    fake.data.objects[0].location = (4.0, 5.0, 6.0)
    backend.flush_once()
    reconciled = _FakeWebUIHelper(())
    assert pump.pump_session(session, reconciled) == 2
    response = _decode_webui_response_data(reconciled.sent_page_data[0][1])
    assert response["ok"] is True
    host_message = _decode_host_message_batch(reconciled.sent_page_data[1][1])[0]
    payload = cast(dict[str, JSONValue], host_message["payload"])
    snapshot = cast(dict[str, JSONValue], payload["snapshot"])

    assert payload["forceReconcile"] is True
    assert snapshot["snapshotRevision"] == cast(int, initial_snapshot["snapshotRevision"]) + 1
    assert cast(dict[str, JSONValue], snapshot["item"])["location"] == [4.0, 5.0, 6.0]
    pump.clear_session(session)


def test_blender_transform_orphan_timeout_forces_reconcile_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake, session, backend, pump, initial_snapshot = _subscribed_transform_pump(
        monkeypatch,
        plugin_id="plugin.blender_transform_orphan",
        client_key="client.blender_transform_orphan",
    )
    controller = pump.interaction_transform.controller
    for transaction in controller.transactions.values():
        transaction.last_activity_monotonic = time.monotonic() - (INTERACTION_TRANSFORM_TIMEOUT_SECONDS + 1.0)

    # First beat notices the expiry and queues the orphan cancel; the next
    # beat executes it and rolls the target back to its begin baseline.
    backend.flush_once()
    backend.flush_once()
    assert backend.restore_writes

    reconciled = _FakeWebUIHelper(())
    assert pump.pump_session(session, reconciled) == 1
    host_message = _decode_host_message_batch(reconciled.sent_page_data[0][1])[0]
    payload = cast(dict[str, JSONValue], host_message["payload"])
    snapshot = cast(dict[str, JSONValue], payload["snapshot"])

    assert payload["forceReconcile"] is True
    assert snapshot["snapshotRevision"] == initial_snapshot["snapshotRevision"]
    assert controller.transactions == {}
    pump.clear_session(session)


def test_blender_transform_owner_match_requires_document_and_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    _fake, session, _backend, pump, _initial_snapshot = _subscribed_transform_pump(
        monkeypatch,
        plugin_id="plugin.blender_transform_identity",
        client_key="client.blender_transform_identity",
    )
    subscription = next(iter(pump.state_scheduler._subscriptions.values()))
    assert pump.interaction_transform.owns_active_transform(subscription) is True

    rotated_document = replace(subscription, document_id="doc.rotated")
    reconnected = replace(subscription, connection_epoch=subscription.connection_epoch + 1)
    assert pump.interaction_transform.owns_active_transform(rotated_document) is False
    assert pump.interaction_transform.owns_active_transform(reconnected) is False

    request = StateReconcileRequest(
        plugin_id=subscription.plugin_id,
        client_key=subscription.client_key,
        surface_id=subscription.surface_id,
        session_id=subscription.session_id,
        document_id=subscription.document_id,
        connection_epoch=subscription.connection_epoch,
        state_keys=(BLENDER_OBJECT_STATE_KEY,),
    )
    assert connection_identity_matches(subscription, request) is True
    assert connection_identity_matches(rotated_document, request) is False
    assert connection_identity_matches(reconnected, request) is False
    pump.clear_session(session)
