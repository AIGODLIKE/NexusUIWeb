from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import CancelledError
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from typing_extensions import override

from nexus_web.backend.webui import actions as backend_actions
from nexus_web.backend.webui.actions import BLENDER_OBJECT_DELETE_ACTION, BLENDER_OBJECT_SELECT_ACTION
from nexus_web.backend.webui.state import fingerprints as backend_state_fingerprints
from nexus_web.backend.webui.state.common import (
    BLENDER_OBJECT_STATE_KEY,
    BLENDER_OBJECTS_STATE_KEY,
    BLENDER_SELECTION_STATE_KEY,
)
from nexus_web.backend.webui.state.context import BlenderStatePollTarget
from nexus_web.contracts.errors import WebSessionErrorCode
from nexus_web.contracts.json import JSONValue
from nexus_web.host.session_port import BlenderWebSessionHostPort
from nexus_web.host.window.registry import WebHostAreaKey, get_web_window_registry
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.webui import request_dispatch
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui.action.builtins import flush_pending_builtin_actions
from nexus_web.runtime.webui.protocol_base import (
    WebUIErrorCode,
)
from nexus_web.runtime.webui.state.guard import StateGuardLedger
from nexus_web.runtime.webui.state.registry import (
    get_state_snapshot,
)
from nexus_web.runtime.webui.state.scheduler import WebUIStateScheduler
from qa.tests.runtime._webui_fixtures import (
    _decode_host_message_batch,
    _decode_last_webui_response,
)
from qa.tests.runtime.backend.webui._blender_state_fixtures import (
    _DEFAULT_QUERY,
    _create_web_session,
    _dispatch_builtin_action,
    _FakeContext,
    _FakeObject,
    _FakeWebUIHelper,
    _FakeWindow,
    _install_fake_blender_state,
    _query,
    _register_fake_window_record,
    _RemovedFakeObject,
    _state_request,
    _web_session,
    _webui_message_event,
)


def test_blender_object_action_rejects_id_outside_source_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_source_members",
        client_key="client.blender_source_members",
    )
    scheduler = WebUIStateScheduler()
    response, _messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="request.get.objects.member_guard",
            method="state.get",
            key="blender.objects",
            query=_query(fields=["id", "type"], limit=1),
        ),
    )
    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)
    snapshot = cast(dict[str, JSONValue], result["snapshot"])
    assert snapshot["ids"] == ["obj:101"]

    view_layer_objects = fake.data.scenes[0].view_layers[0].objects
    view_layer_objects.values[:] = [fake.data.objects[1], fake.data.objects[0]]
    action = _dispatch_builtin_action(
        session=session,
        scheduler=scheduler,
        name=BLENDER_OBJECT_DELETE_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECTS_STATE_KEY,
            "canonicalKey": result["canonicalKey"],
            "stateRef": result["stateRef"],
        },
    )

    assert action.response.error is not None
    assert action.response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
    assert [obj.session_uid for obj in fake.data.objects] == [101, 102, 103, 201]


@pytest.mark.parametrize("source", ["current", "failed", "reconnected", "rebound"])
def test_only_current_document_and_window_can_finish_delete(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, source: str
) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    store = WebSessionStore()
    session = _create_web_session(store, plugin_id="plugin.blender_delete", client_key="client.blender_delete")
    _register_fake_window_record(tmp_path, session)
    manager = fake.data.window_managers[0]
    window = manager.windows[0]

    def operator(execution: str, undo: bool) -> set[str]:
        assert (execution, undo) == ("EXEC_DEFAULT", True)
        return backend_actions._execute_object_delete(None, None)

    def override_context(**kwargs: object) -> nullcontext[None]:
        assert kwargs == {"window": window, "scene": window.scene, "view_layer": window.view_layer}
        return nullcontext()

    monkeypatch.setattr(_FakeObject, "is_editable", True, raising=False)
    monkeypatch.setattr(
        fake, "context", SimpleNamespace(mode="OBJECT", temp_override=override_context, window_manager=manager)
    )
    monkeypatch.setattr(fake, "ops", SimpleNamespace(nexus_web=SimpleNamespace(delete_object=operator)))
    invalidated: list[str] = []
    invalidate = request_dispatch.invalidate_builtin_state_subscriptions

    def record_invalidation(*, key: str) -> int:
        invalidated.append(key)
        return invalidate(key=key)

    monkeypatch.setattr(request_dispatch, "invalidate_builtin_state_subscriptions", record_invalidation)
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    snapshot, _ = pump.state_scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="snapshot",
            method="state.get",
            key=BLENDER_OBJECT_STATE_KEY,
            query=_query(id="obj:102", fields=["id"]),
        ),
    )
    assert snapshot.error is None and isinstance(snapshot.result, dict)
    helper = _FakeWebUIHelper(
        (
            _webui_message_event(
                session,
                {
                    "protocolVersion": 1,
                    "messageType": "request",
                    "channel": "action",
                    "method": "action.call",
                    "requestId": "delete",
                    "sessionId": session.session_id,
                    "documentId": session.document_id,
                    "name": BLENDER_OBJECT_DELETE_ACTION,
                    "payload": {
                        "id": "obj:102",
                        "stateKey": BLENDER_OBJECT_STATE_KEY,
                        "canonicalKey": snapshot.result["canonicalKey"],
                        "stateRef": snapshot.result["stateRef"],
                    },
                },
            ),
        )
    )
    assert pump.pump_session(session, helper) == 1
    assert not helper.sent_page_data and len(fake.data.objects.values) == 4

    if source == "failed":
        store.mark_session_error(
            session.session_id, code=WebSessionErrorCode.HELPER_UNAVAILABLE, message="Lost surface"
        )
    elif source == "reconnected":
        store.activate_context(
            session.session_id,
            document_id=str(session.document_id),
            context_token="replacement",
            url=session.source.value,
            trusted=True,
            helper_epoch=1,
        )
    elif source == "rebound":
        manager.windows[0] = _FakeWindow(
            scene=window.scene, view_layer=window.view_layer, pointer=201, screen=window.screen
        )
        get_web_window_registry().update_area_key(
            plugin_id=session.plugin_id,
            window_key="main",
            area_key=WebHostAreaKey(window_pointer=201, area_pointer=300),
        )

    flush_pending_builtin_actions()
    assert [obj.session_uid for obj in fake.data.objects] == (
        [101, 103, 201] if source == "current" else [101, 102, 103, 201]
    )
    assert invalidated == (
        ["blender.activeObject", "blender.objects", "blender.object", "blender.selection"]
        if source == "current"
        else []
    )
    if source == "current":
        assert _decode_last_webui_response(helper)["result"] == {"id": "obj:102", "deleted": True}
        assert [obj.session_uid for obj in window.view_layer.objects.values] == [101]
    elif source == "rebound":
        error = cast(dict[str, JSONValue], _decode_last_webui_response(helper)["error"])
        assert error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
    else:
        assert not helper.sent_page_data


@pytest.mark.parametrize("change", ["snapshot", "object", "window"])
def test_deferred_delete_rechecks_before_writing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, change: str) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    session = _web_session(plugin_id="plugin.deferred_delete", client_key="client.deferred_delete")
    _register_fake_window_record(tmp_path, session)
    scheduler = WebUIStateScheduler()
    response, _ = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="get-before-delete",
            method="state.get",
            key=BLENDER_OBJECT_STATE_KEY,
            query=_query(id="obj:102", fields=["id"]),
        ),
    )
    assert response.error is None and isinstance(response.result, dict)

    def change_after_admission() -> None:
        assert len(fake.data.objects.values) == 4
        if change == "snapshot":
            scheduler.invalidate_state_key(key=BLENDER_OBJECT_STATE_KEY)
        elif change == "object":
            fake.data.objects.remove(fake.data.objects[1], do_unlink=True)
        else:
            fake.data.window_managers[0].windows.clear()

    result = _dispatch_builtin_action(
        session=session,
        scheduler=scheduler,
        name=BLENDER_OBJECT_DELETE_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECT_STATE_KEY,
            "canonicalKey": response.result["canonicalKey"],
            "stateRef": response.result["stateRef"],
        },
        before_timer=change_after_admission,
    )
    expected = WebUIErrorCode.STATE_NOT_FOUND if change == "object" else WebUIErrorCode.RESYNC_REQUIRED
    assert result.response.error is not None and result.response.error["code"] == expected.value
    assert not result.invalidates
    assert len(fake.data.objects.values) == (3 if change == "object" else 4)


def test_closing_document_cancels_queued_delete(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    store = WebSessionStore()
    session = _create_web_session(store, plugin_id="plugin.close_delete", client_key="client.close_delete")
    _register_fake_window_record(tmp_path, session)
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())
    snapshot, _ = pump.state_scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="get-before-close",
            method="state.get",
            key=BLENDER_OBJECT_STATE_KEY,
            query=_query(id="obj:102", fields=["id"]),
        ),
    )
    assert snapshot.error is None and isinstance(snapshot.result, dict)
    with pytest.raises(CancelledError):
        _dispatch_builtin_action(
            session=session,
            scheduler=pump.state_scheduler,
            name=BLENDER_OBJECT_DELETE_ACTION,
            payload={
                "id": "obj:102",
                "stateKey": BLENDER_OBJECT_STATE_KEY,
                "canonicalKey": snapshot.result["canonicalKey"],
                "stateRef": snapshot.result["stateRef"],
            },
            before_timer=lambda: pump.clear_session(session),
        )
    assert [obj.session_uid for obj in fake.data.objects] == [101, 102, 103, 201]


def test_blender_object_delete_rejects_stale_state_ref(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_stale_delete",
        client_key="client.blender_stale_delete",
    )
    scheduler = WebUIStateScheduler()
    response, _messages = scheduler.handle_request(
        session=session,
        origin="local",
        request=_state_request(
            session=session,
            request_id="request.get.object.stale",
            method="state.get",
            key="blender.object",
            query=_query(id="obj:102", fields=["id", "type"]),
        ),
    )
    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)
    assert scheduler.invalidate_state_key(key=BLENDER_OBJECT_STATE_KEY) == 0

    action = _dispatch_builtin_action(
        session=session,
        scheduler=scheduler,
        name=BLENDER_OBJECT_DELETE_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECT_STATE_KEY,
            "canonicalKey": result["canonicalKey"],
            "stateRef": result["stateRef"],
        },
    )

    assert action.response.error is not None
    assert action.response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
    assert [obj.session_uid for obj in fake.data.objects] == [101, 102, 103, 201]


def test_blender_object_delete_rejects_state_ref_from_other_client(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    scheduler = WebUIStateScheduler()
    owner = _web_session(
        plugin_id="plugin.blender_ref_owner",
        client_key="client.blender_ref_owner",
    )
    other = _web_session(
        plugin_id="plugin.blender_ref_other",
        client_key="client.blender_ref_other",
    )
    response, _messages = scheduler.handle_request(
        session=owner,
        origin="local",
        request=_state_request(
            session=owner,
            request_id="request.get.object.owner_ref",
            method="state.get",
            key="blender.object",
            query=_query(id="obj:102", fields=["id", "type"]),
        ),
    )
    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)

    action = _dispatch_builtin_action(
        session=other,
        scheduler=scheduler,
        name=BLENDER_OBJECT_DELETE_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECT_STATE_KEY,
            "canonicalKey": result["canonicalKey"],
            "stateRef": result["stateRef"],
        },
    )

    assert action.response.error is not None
    assert action.response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
    assert [obj.session_uid for obj in fake.data.objects] == [101, 102, 103, 201]


def test_state_ref_overflow_discards_revision_scope() -> None:
    ledger = StateGuardLedger()
    session = _web_session(
        plugin_id="plugin.blender_ref_overflow",
        client_key="client.blender_ref_overflow",
    )
    ledger.issue_state_ref(
        session=session,
        state_key=BLENDER_OBJECT_STATE_KEY,
        canonical_key='blender.object:{"id":"obj:0"}',
        query={"id": "obj:0"},
        member_ids=frozenset({"obj:0"}),
    )
    ledger.bump_revisions(key=BLENDER_OBJECT_STATE_KEY)

    for index in range(1, 4097):
        object_id = f"obj:{index}"
        ledger.issue_state_ref(
            session=session,
            state_key=BLENDER_OBJECT_STATE_KEY,
            canonical_key=f'blender.object:{{"id":"{object_id}"}}',
            query={"id": object_id},
            member_ids=frozenset({object_id}),
        )

    assert len(ledger._state_refs) == 4096
    assert ledger._state_ref_revisions == {}


def test_blender_builtin_action_rejects_ambiguous_guard_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_ambiguous_guard",
        client_key="client.blender_ambiguous_guard",
    )

    action = _dispatch_builtin_action(
        session=session,
        scheduler=WebUIStateScheduler(),
        name=BLENDER_OBJECT_DELETE_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECT_STATE_KEY,
            "canonicalKey": 'blender.object:{"id":"obj:102"}',
            "stateRef": "ref_missing",
            "subscriptionId": "sub_missing",
            "snapshotRevision": 1,
        },
    )

    assert action.response.error is not None
    assert action.response.error["code"] == WebUIErrorCode.INVALID_PARAMS.value


def test_blender_builtin_action_rejects_stale_state_ref(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_blender_state(monkeypatch)
    session = _web_session(
        plugin_id="plugin.blender_no_danger",
        client_key="client.blender_no_danger",
    )
    scheduler = WebUIStateScheduler()

    action = _dispatch_builtin_action(
        session=session,
        scheduler=scheduler,
        name=BLENDER_OBJECT_SELECT_ACTION,
        payload={
            "id": "obj:102",
            "stateKey": BLENDER_OBJECTS_STATE_KEY,
            "canonicalKey": 'blender.objects:{"fields":["id","type"]}',
            "stateRef": "ref_missing",
        },
    )

    assert action.response.error is not None
    assert action.response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value


def test_blender_action_invalidates_builtin_state_across_clients(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)
    store = WebSessionStore()
    actor = _create_web_session(
        store,
        plugin_id="plugin.blender_actor",
        client_key="client.blender_actor",
    )
    observer = _create_web_session(
        store,
        plugin_id="plugin.blender_observer",
        client_key="client.blender_observer",
    )
    pump = WebUIEventPump(session_store=store, host_port=BlenderWebSessionHostPort())

    observer_subscribe = _FakeWebUIHelper(
        (
            _webui_message_event(
                observer,
                {
                    "protocolVersion": 1,
                    "messageType": "request",
                    "channel": "state",
                    "method": "state.subscribe",
                    "requestId": "request.observer.selection",
                    "sessionId": observer.session_id,
                    "documentId": observer.document_id,
                    "key": "blender.selection",
                    "query": _query(fields=["id", "type"]),
                },
            ),
        )
    )
    assert pump.pump_session(observer, observer_subscribe) == 1

    actor_subscribe = _FakeWebUIHelper(
        (
            _webui_message_event(
                actor,
                {
                    "protocolVersion": 1,
                    "messageType": "request",
                    "channel": "state",
                    "method": "state.subscribe",
                    "requestId": "request.actor.objects",
                    "sessionId": actor.session_id,
                    "documentId": actor.document_id,
                    "key": "blender.objects",
                    "query": _query(fields=["id", "type", "selected", "active"]),
                },
            ),
        )
    )
    assert pump.pump_session(actor, actor_subscribe) == 1
    actor_response = _decode_last_webui_response(actor_subscribe)
    actor_result = cast(dict[str, JSONValue], actor_response["result"])
    actor_snapshot = _decode_host_message_batch(actor_subscribe.sent_page_data[0][1])[0]
    actor_snapshot_payload = cast(dict[str, JSONValue], actor_snapshot["payload"])
    actor_snapshot_body = cast(dict[str, JSONValue], actor_snapshot_payload["snapshot"])

    actor_action = _FakeWebUIHelper(
        (
            _webui_message_event(
                actor,
                {
                    "protocolVersion": 1,
                    "messageType": "request",
                    "channel": "action",
                    "method": "action.call",
                    "requestId": "request.actor.select",
                    "sessionId": actor.session_id,
                    "documentId": actor.document_id,
                    "name": BLENDER_OBJECT_SELECT_ACTION,
                    "payload": {
                        "id": "obj:102",
                        "stateKey": BLENDER_OBJECTS_STATE_KEY,
                        "canonicalKey": actor_result["canonicalKey"],
                        "subscriptionId": actor_result["subscriptionId"],
                        "snapshotRevision": actor_snapshot_body["snapshotRevision"],
                    },
                },
            ),
        )
    )
    assert pump.pump_session(actor, actor_action) == 1
    action_response = _decode_last_webui_response(actor_action)
    assert action_response["ok"] is True

    observer_flush = _FakeWebUIHelper(())
    assert pump.pump_session(observer, observer_flush) == 1
    observer_messages = _decode_host_message_batch(observer_flush.sent_page_data[0][1])
    observer_payload = cast(dict[str, JSONValue], observer_messages[0]["payload"])
    observer_snapshot = cast(dict[str, JSONValue], observer_payload["snapshot"])
    observer_items = cast(list[JSONValue], observer_snapshot["items"])

    assert [cast(dict[str, JSONValue], item)["id"] for item in observer_items] == ["obj:102"]


def test_blender_context_window_id_is_session_local_token(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    _install_fake_blender_state(monkeypatch)
    session = _web_session(plugin_id="plugin.blender_window_id", client_key="client.blender_window_id")
    _register_fake_window_record(tmp_path, session)

    response, _messages = WebUIStateScheduler().handle_request(
        session=session,
        origin="local",
        request=_state_request(session=session, request_id="request.context.window_id", method="state.get"),
    )

    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)
    snapshot = cast(dict[str, JSONValue], result["snapshot"])
    item = cast(dict[str, JSONValue], snapshot["item"])
    assert item["windowId"] == "window:0:0"
    assert item["windowId"] != "window:200"


def test_blender_context_uses_host_record_not_runtime_bpy_context(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    other_scene = fake.data.scenes[1]
    fake.context = _FakeContext(window=_FakeWindow(scene=other_scene, view_layer=other_scene.view_layers[0]))
    session = _web_session(plugin_id="plugin.blender_no_context", client_key="client.blender_no_context")
    _register_fake_window_record(tmp_path, session)

    response, _messages = WebUIStateScheduler().handle_request(
        session=session,
        origin="local",
        request=_state_request(session=session, request_id="request.context.bound", method="state.get"),
    )

    assert response.error is None
    result = cast(dict[str, JSONValue], response.result)
    snapshot = cast(dict[str, JSONValue], result["snapshot"])
    item = cast(dict[str, JSONValue], snapshot["item"])
    assert item["sceneId"] == "scene:11"


def test_blender_dirty_fingerprint_uses_subscribed_view_layer(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    hidden_query: Mapping[str, JSONValue] = {
        "sceneId": "scene:11",
        "viewLayerId": "viewlayer:scene:11:HiddenLayer",
    }

    target = BlenderStatePollTarget(
        state_key="blender.selection",
        canonical_key="blender.selection:hidden",
        query=hidden_query,
        fields=("id", "type"),
        connection_epoch=1,
    )
    before = backend_state_fingerprints.state_dirty_fingerprints(fake, (target,))
    fake.data.scenes[0].view_layers[1].objects.values[0].selected = True
    after = backend_state_fingerprints.state_dirty_fingerprints(fake, (target,))

    assert before != after


def test_blender_dirty_fingerprint_isolated_removed_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    fake.data.scenes[0].view_layers[0].objects.values[0] = _RemovedFakeObject(
        session_uid=101,
        name="Removed",
        type="MESH",
    )
    target = BlenderStatePollTarget(
        state_key="blender.selection",
        canonical_key="blender.selection:main",
        query=_DEFAULT_QUERY,
        fields=("id", "type"),
        connection_epoch=1,
    )

    fingerprints = backend_state_fingerprints.state_dirty_fingerprints(fake, (target,))

    assert fingerprints[0].value == ("error", "provider_failed")


def test_blender_selection_dirty_fingerprint_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)
    select_calls: dict[int, int] = {}

    class _CountingObject(_FakeObject):
        @override
        def select_get(self, *, view_layer: object | None = None) -> bool:
            select_calls[self.session_uid] = select_calls.get(self.session_uid, 0) + 1
            return super().select_get(view_layer=view_layer)

    objects: list[_FakeObject] = [
        _CountingObject(
            session_uid=1000 + index,
            name=f"Object {index}",
            type="MESH",
            selected=index >= 1000,
        )
        for index in range(1005)
    ]
    fake.data.objects.values = objects
    fake.data.scenes[0].view_layers[0].objects.values = objects
    target = BlenderStatePollTarget(
        state_key=BLENDER_SELECTION_STATE_KEY,
        canonical_key="blender.selection:bounded",
        query=_DEFAULT_QUERY,
        fields=("id", "type"),
        connection_epoch=1,
    )

    fingerprints = backend_state_fingerprints.state_dirty_fingerprints(fake, (target,))

    assert fingerprints[0].state_key == BLENDER_SELECTION_STATE_KEY
    assert sum(select_calls.values()) == 1000
    assert all(uid not in select_calls for uid in range(2000, 2005))


def test_blender_state_accepts_trusted_local_document(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)

    snapshot = get_state_snapshot(
        "blender.objects",
        {"fields": ["id", "type"], "sceneId": "scene:11"},
        plugin_id="plugin.blender_trusted_local",
        client_key="client.blender_trusted_local",
        origin="local",
        window_key="main",
    )

    items = cast(list[JSONValue], snapshot.snapshot["items"])
    assert cast(dict[str, JSONValue], items[0]) == {"id": "obj:101", "type": "MESH"}
