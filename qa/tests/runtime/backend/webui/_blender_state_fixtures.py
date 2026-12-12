from __future__ import annotations

__all__ = [
    "_create_web_session",
    "_DEFAULT_QUERY",
    "_dispatch_builtin_action",
    "_fake_bpy",
    "_FakeContext",
    "_FakeDepsgraph",
    "_FakeDepsgraphUpdate",
    "_FakeEdOps",
    "_FakeNexusWebOps",
    "_FakeObject",
    "_FakeOps",
    "_FakeWebUIHelper",
    "_FakeWindow",
    "_install_fake_blender_state",
    "_MutableClock",
    "_MutableTransformObject",
    "_query",
    "_register_fake_window_record",
    "_RemovedFakeObject",
    "_SequenceOnlyVector",
    "_snapshot_from_message",
    "_snapshot_item",
    "_state_request",
    "_subscribed_transform_pump",
    "_web_session",
    "_webui_message_event",
    "Object",
    "Scene",
]

from collections.abc import Callable, Iterator
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast, overload

import pytest
from typing_extensions import override

from nexus_web import web
from nexus_web.backend import environment as backend_environment
from nexus_web.backend.webui.state.common import (
    BLENDER_OBJECT_STATE_KEY,
)
from nexus_web.backend.webui.state.context import BlenderStatePollTarget
from nexus_web.cef.page_data import PageDataMessage, PageDataStatus, PageDataTarget, PageDataWrite
from nexus_web.contracts.availability import WebHelperProcessInfo
from nexus_web.contracts.json import JSONValue
from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest
from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
from nexus_web.contracts.window import WebWindowSpec
from nexus_web.host import (
    WebHostAreaKey,
    clear_web_window_records,
    get_web_window_registry,
    plan_web_window_session,
)
from nexus_web.host import webui_state as host_webui_state
from nexus_web.host.session_port import BlenderWebSessionHostPort
from nexus_web.runtime.session.state.store import WebSessionStore
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.session.webui.interaction import WebUIInteractionTransformPump
from nexus_web.runtime.webui.action.builtins import (
    BuiltinActionDispatchResult,
    dispatch_builtin_webui_action,
    flush_pending_builtin_actions,
)
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.host_message import HostMessage
from nexus_web.runtime.webui.interaction.transform_controller import (
    WebUIInteractionTransformController,
)
from nexus_web.runtime.webui.protocol import WebUIActionRequest, WebUIStateRequest
from nexus_web.runtime.webui.protocol_base import (
    encode_base64_json,
)
from nexus_web.runtime.webui.state.registry import (
    discard_builtin_state_providers,
)
from nexus_web.runtime.webui.state.scheduler import WebUIStateScheduler
from qa.tests.runtime._webui_fixtures import (
    _decode_host_message_batch,
    _decode_last_webui_response,
    _FakeInteractionTransformBackend,
    _helper_running,
    _interaction_transform_begin_payload,
    _interaction_transform_request,
)

_DEFAULT_QUERY: dict[str, JSONValue] = {
    "sceneId": "scene:11",
    "viewLayerId": "viewlayer:scene:11:ViewLayer",
}


@dataclass(slots=True)
class _FakeObject:
    session_uid: int
    name: str
    type: str
    selected: bool = False
    visible: bool = True
    location: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation_mode: str = "XYZ"
    rotation_euler: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation_quaternion: tuple[float, float, float, float] = (1.0, 0.0, 0.0, 0.0)
    rotation_axis_angle: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 0.0)
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    mode: str = "OBJECT"

    def select_get(self, *, view_layer: object | None = None) -> bool:
        del view_layer
        return self.selected

    def visible_get(self, *, view_layer: object | None = None) -> bool:
        del view_layer
        return self.visible

    def select_set(self, state: bool, *, view_layer: object | None = None) -> None:
        del view_layer
        self.selected = state


class Object:
    pass


class Scene:
    pass


@dataclass(frozen=True, slots=True)
class _FakeDepsgraphUpdate:
    id: object
    is_updated_transform: bool = True
    is_updated_geometry: bool = False
    is_updated_shading: bool = False


@dataclass(frozen=True, slots=True)
class _FakeDepsgraph:
    updates: tuple[_FakeDepsgraphUpdate, ...]


class _MutableClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _RemovedFakeObject(_FakeObject):
    @override
    def select_get(self, *, view_layer: object | None = None) -> bool:
        del view_layer
        raise ReferenceError("Object has been removed")


class _SequenceOnlyVector:
    def __init__(self, *items: float) -> None:
        self._items = items

    def __len__(self) -> int:
        return len(self._items)

    def __getitem__(self, index: int) -> float:
        return self._items[index]


class _MutableTransformObject(Protocol):
    location: object
    rotation_mode: str
    rotation_euler: object
    rotation_quaternion: object
    rotation_axis_angle: object
    scale: object


@dataclass(slots=True)
class _FakeViewLayerObjects:
    active: _FakeObject | None
    values: list[_FakeObject]

    def __iter__(self) -> Iterator[_FakeObject]:
        return iter(self.values)


@dataclass(slots=True)
class _FakeViewLayer:
    name: str
    objects: _FakeViewLayerObjects


class _FakeObjectData:
    def __init__(self, objects: list[_FakeObject], linked_layers: list[_FakeViewLayer]) -> None:
        self.values = list(objects)
        self.linked_layers = linked_layers

    def __iter__(self) -> Iterator[_FakeObject]:
        return iter(self.values)

    @overload
    def __getitem__(self, index: int) -> _FakeObject: ...

    @overload
    def __getitem__(self, index: slice) -> list[_FakeObject]: ...

    def __getitem__(self, index: int | slice) -> _FakeObject | list[_FakeObject]:
        return self.values[index]

    @overload
    def __setitem__(self, index: int, value: _FakeObject) -> None: ...

    @overload
    def __setitem__(self, index: slice, value: list[_FakeObject]) -> None: ...

    def __setitem__(self, index: int | slice, value: _FakeObject | list[_FakeObject]) -> None:
        if isinstance(index, slice):
            self.values[index] = cast(list[_FakeObject], value)
        else:
            self.values[index] = cast(_FakeObject, value)

    def remove(self, obj: _FakeObject, *, do_unlink: bool = False) -> None:
        self.values.remove(obj)
        if not do_unlink:
            return
        for view_layer in self.linked_layers:
            if obj in view_layer.objects.values:
                view_layer.objects.values.remove(obj)
            if view_layer.objects.active is obj:
                view_layer.objects.active = None

    def clear(self) -> None:
        self.values.clear()


@dataclass(slots=True)
class _FakeScene:
    session_uid: int
    name: str
    view_layers: list[_FakeViewLayer]


@dataclass(slots=True)
class _FakeArea:
    pointer: int = 300
    type: str = "VIEW_3D"
    redraws: int = 0

    def as_pointer(self) -> int:
        return self.pointer

    def tag_redraw(self) -> None:
        self.redraws += 1


@dataclass(slots=True)
class _FakeScreen:
    areas: list[_FakeArea]


@dataclass(slots=True)
class _FakeWindow:
    scene: _FakeScene
    view_layer: _FakeViewLayer
    pointer: int = 200
    screen: _FakeScreen | None = None

    def as_pointer(self) -> int:
        return self.pointer


@dataclass(slots=True)
class _FakeWindowManager:
    windows: list[_FakeWindow]


@dataclass(slots=True)
class _FakeContext:
    window: _FakeWindow | None = None


@dataclass(slots=True)
class _FakeData:
    objects: _FakeObjectData
    scenes: list[_FakeScene]
    window_managers: list[_FakeWindowManager]


@dataclass(slots=True)
class _FakeEdOps:
    undo_messages: list[str]
    fail: bool = False

    def undo_push(self, *, message: str) -> None:
        if self.fail:
            raise RuntimeError("undo push failed")
        self.undo_messages.append(message)


@dataclass(slots=True)
class _FakeNexusWebOps:
    undo_marker_calls: int = 0

    def interaction_transform_undo_marker(self) -> set[str]:
        self.undo_marker_calls += 1
        return {"FINISHED"}


@dataclass(slots=True)
class _FakeOps:
    ed: _FakeEdOps
    nexus_web: _FakeNexusWebOps | None = None


@dataclass(slots=True)
class _FakeBpy:
    data: _FakeData
    context: _FakeContext | None = None
    ops: _FakeOps | None = None


def _subscribed_transform_pump(
    monkeypatch: pytest.MonkeyPatch,
    *,
    plugin_id: str,
    client_key: str,
) -> tuple[_FakeBpy, WebSessionInfo, _FakeInteractionTransformBackend, WebUIEventPump, dict[str, JSONValue]]:
    """Build a pump with one object subscription and one begun transform transaction."""

    fake = _install_fake_blender_state(monkeypatch)
    store = WebSessionStore()
    session = _create_web_session(
        store,
        plugin_id=plugin_id,
        client_key=client_key,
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
                    "requestId": "request.transform.reconcile.subscribe",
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
                    request_id="request.transform.reconcile.begin",
                    method="interaction.transform.begin",
                    payload=_interaction_transform_begin_payload(),
                ),
            ),
        )
    )
    assert pump.pump_session(session, begin) == 1
    assert _decode_last_webui_response(begin)["ok"] is True
    return fake, session, backend, pump, initial_snapshot


def _install_fake_blender_state(monkeypatch: pytest.MonkeyPatch) -> _FakeBpy:
    discard_builtin_state_providers()
    clear_web_window_records()
    monkeypatch.setattr(host_webui_state, "_installed", False)
    monkeypatch.setattr(host_webui_state, "_install_pending", False)
    monkeypatch.setattr(host_webui_state, "install_blender_webui_state_watchers", _skip_watchers)
    monkeypatch.setattr(host_webui_state, "register_object_delete_operator", lambda: None)
    monkeypatch.setattr(host_webui_state, "register_interaction_transform_undo_operator", lambda: True)
    monkeypatch.setattr(host_webui_state, "unregister_interaction_transform_undo_operator", lambda: None)
    fake = _fake_bpy()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: fake)
    host_webui_state.install_web_host_builtin_state_providers()
    return fake


def _fake_bpy() -> _FakeBpy:
    cube = _FakeObject(
        session_uid=101,
        name="Cube",
        type="MESH",
        selected=True,
        visible=True,
        location=(1.0, 2.0, 3.0),
    )
    light = _FakeObject(session_uid=102, name="Key Light", type="LIGHT", selected=False, visible=True)
    hidden_in_layer = _FakeObject(session_uid=103, name="Hidden Layer Object", type="EMPTY")
    other_scene_object = _FakeObject(session_uid=201, name="Other Scene Cube", type="MESH")
    view_layer = _FakeViewLayer(name="ViewLayer", objects=_FakeViewLayerObjects(active=cube, values=[cube, light]))
    hidden_view_layer = _FakeViewLayer(
        name="HiddenLayer",
        objects=_FakeViewLayerObjects(active=hidden_in_layer, values=[hidden_in_layer]),
    )
    scene = _FakeScene(session_uid=11, name="Scene", view_layers=[view_layer, hidden_view_layer])
    other_view_layer = _FakeViewLayer(
        name="ViewLayer",
        objects=_FakeViewLayerObjects(active=other_scene_object, values=[other_scene_object]),
    )
    other_scene = _FakeScene(session_uid=22, name="Other Scene", view_layers=[other_view_layer])
    window = _FakeWindow(scene=scene, view_layer=view_layer, screen=_FakeScreen(areas=[_FakeArea()]))
    data = _FakeData(
        objects=_FakeObjectData(
            [cube, light, hidden_in_layer, other_scene_object],
            [view_layer, hidden_view_layer, other_view_layer],
        ),
        scenes=[scene, other_scene],
        window_managers=[_FakeWindowManager(windows=[window])],
    )
    return _FakeBpy(data=data)


def _query(**extra: JSONValue) -> dict[str, JSONValue]:
    query = dict(_DEFAULT_QUERY)
    query.update(extra)
    return query


def _web_session(*, plugin_id: str, client_key: str) -> WebSessionInfo:
    return _create_web_session(
        WebSessionStore(),
        plugin_id=plugin_id,
        client_key=client_key,
    )


def _create_web_session(
    store: WebSessionStore,
    *,
    plugin_id: str,
    client_key: str,
) -> WebSessionInfo:
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id=plugin_id,
            client_key=client_key,
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
            window_key="main",
        )
    )
    store.remember_page_generation(session.session_id, helper_epoch=1, page_generation=1)
    return store.activate_context(
        session.session_id,
        document_id=f"document_{session.session_id}",
        context_token=f"context_{session.session_id}",
        url=session.source.value,
        trusted=True,
        helper_epoch=1,
    )


def _webui_message_event(session: WebSessionInfo, payload: dict[str, JSONValue]) -> WebUIHelperEvent:
    return WebUIHelperEvent(
        sequence=1,
        kind="ordered",
        payload=encode_base64_json(payload),
        surface_id=session.surface_id,
        helper_epoch=1,
        context_token=f"context_{session.session_id}",
        coalesce_key="test-operation",
    )


def _state_request(
    *,
    session: WebSessionInfo,
    request_id: str,
    method: str,
    key: str = "blender.context",
    query: JSONValue = None,
) -> WebUIStateRequest:
    document_id = session.document_id
    assert document_id is not None
    return WebUIStateRequest(
        request_id=request_id,
        session_id=session.session_id,
        document_id=document_id,
        method=method,
        key=key,
        query=query,
        subscription_id=None,
    )


def _register_fake_window_record(tmp_path: Path, session: WebSessionInfo) -> None:
    window_key = session.window_key
    assert window_key is not None
    (tmp_path / "index.html").write_text("<html><head></head></html>", encoding="utf-8")
    plan = plan_web_window_session(
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        window_key=window_key,
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((320, 180))),
        default_root=tmp_path,
        area_key=WebHostAreaKey(window_pointer=200, area_pointer=300),
    )
    registry = get_web_window_registry()
    registry.register(plan.record, replace_existing=True)
    registry.bind_session(
        plugin_id=session.plugin_id,
        window_key=window_key,
        session_id=session.session_id,
        surface_id=session.surface_id,
    )


def _snapshot_item(message: HostMessage) -> JSONValue:
    return _snapshot_from_message(message)["item"]


def _snapshot_from_message(message: HostMessage) -> dict[str, JSONValue]:
    payload = cast(dict[str, JSONValue], message.payload)
    return cast(dict[str, JSONValue], payload["snapshot"])


def _dispatch_builtin_action(
    *,
    session: WebSessionInfo,
    scheduler: WebUIStateScheduler,
    name: str,
    payload: JSONValue,
    before_timer: Callable[[], None] | None = None,
) -> BuiltinActionDispatchResult:
    document_id = session.document_id
    assert document_id is not None
    result = dispatch_builtin_webui_action(
        plugin_id=session.plugin_id,
        client_key=session.client_key,
        session_id=session.session_id,
        document_id=document_id,
        surface_id=session.surface_id,
        window_key=session.window_key,
        origin="local",
        request=WebUIActionRequest(
            request_id=f"request.{name}",
            session_id=session.session_id,
            document_id=document_id,
            name=name,
            payload=payload,
        ),
        validate_state_guard=lambda action_payload, allowed_state_keys: scheduler.validate_action_state_guard(
            session=session,
            payload=action_payload,
            allowed_state_keys=allowed_state_keys,
        ),
    )
    if before_timer is not None:
        assert isinstance(result, Future) and not result.done()
        before_timer()
    if isinstance(result, Future):
        flush_pending_builtin_actions()
        return result.result(timeout=0)
    assert result is not None
    return result


class _FakeWebUIHelper:
    def __init__(self, events: tuple[WebUIHelperEvent, ...]) -> None:
        self._events = events
        self.delivery_status: PageDataStatus = "dispatched"
        self.sent_page_data: list[tuple[str, tuple[PageDataMessage, ...]]] = []

    def page_data_checkpoint(self, surface: str, target: PageDataTarget) -> int:
        return len(self.sent_page_data)

    def page_data_status(self, surface: str, target: PageDataTarget, end: int = 0) -> PageDataStatus:
        return self.delivery_status

    def read_webui_events(self, surface_id: str) -> tuple[WebUIHelperEvent, ...]:
        return tuple(event for event in self._events if event.surface_id == surface_id)

    def send_page_data(
        self, surface_id: str, *, target: PageDataTarget, messages: tuple[PageDataMessage, ...]
    ) -> PageDataWrite:
        assert target.page_generation == 1
        self.sent_page_data.append((surface_id, messages))
        return "accepted"

    def mark_control_channel_failed(self, message: str) -> WebHelperProcessInfo:
        del message
        return _helper_running()


def _skip_watchers(
    mark_dirty: Callable[[tuple[str, ...]], None],
    *,
    poll_targets: Callable[[], tuple[BlenderStatePollTarget, ...]] | None = None,
    should_poll: Callable[[], bool] | None = None,
) -> bool:
    del mark_dirty
    del poll_targets
    del should_poll
    return True
