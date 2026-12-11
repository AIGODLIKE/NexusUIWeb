from __future__ import annotations

from collections.abc import Callable
from typing import cast

import pytest

from nexus_web.backend import environment
from nexus_web.backend.webui import actions as backend_actions
from nexus_web.backend.webui import interaction_transform as backend_interaction_transform
from nexus_web.backend.webui.state import watchers as webui_state_watchers
from nexus_web.client_context import create_client_context
from nexus_web.contracts.json import JSONValue
from nexus_web.host import webui_state as host_webui_state
from nexus_web.runtime.webui.protocol_base import (
    WebUIErrorCode,
    WebUIProtocolError,
)
from nexus_web.runtime.webui.state.query import validate_plugin_state_key
from nexus_web.runtime.webui.state.registry import (
    StateProviderSchema,
    describe_state,
    get_state_snapshot,
    register_state_provider,
)
from qa.tests._webui_tokens import (
    NEXUS_WEB_STATE_PLUGIN_READ,
)
from qa.tests.runtime.backend._backend_fixtures import _FakeBpyEnvironment
from qa.tests.runtime.backend.webui._blender_state_fixtures import (
    _install_fake_blender_state,
    _query,
)


def test_blender_builtin_state_describe_keeps_sensitivity_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _install_fake_blender_state(monkeypatch)

    described = describe_state(
        "blender.objects",
        plugin_id="plugin.blender_state",
        client_key="client.blender_state",
    )
    state = cast(dict[str, JSONValue], cast(list[JSONValue], described["states"])[0])
    assert state["key"] == "blender.objects"
    query_info = cast(dict[str, JSONValue], state["query"])
    assert query_info["defaultLimit"] == 100
    assert query_info["maxLimit"] == 1000
    assert query_info["parameters"] == ["sceneId", "viewLayerId"]

    with_requested_name = get_state_snapshot(
        "blender.objects",
        _query(fields=["id", "name", "type"]),
        plugin_id="plugin.blender_state",
        client_key="client.blender_state",
        origin="local",
        window_key="main",
    )
    named_items = cast(list[JSONValue], with_requested_name.snapshot["items"])
    assert cast(dict[str, JSONValue], named_items[0]) == {
        "id": "obj:101",
        "name": fake.data.objects[0].name,
        "type": "MESH",
    }
    assert [cast(dict[str, JSONValue], item)["id"] for item in named_items] == ["obj:101", "obj:102"]

    hidden_layer = get_state_snapshot(
        "blender.objects",
        {"fields": ["id", "type"], "sceneId": "scene:11", "viewLayerId": "viewlayer:scene:11:HiddenLayer"},
        plugin_id="plugin.blender_state",
        client_key="client.blender_state",
        origin="local",
        window_key="main",
    )
    hidden_items = cast(list[JSONValue], hidden_layer.snapshot["items"])
    assert hidden_items == [{"id": "obj:103", "type": "EMPTY"}]

    with_name = get_state_snapshot(
        "blender.objects",
        _query(fields=["id", "name", "type"]),
        plugin_id="plugin.blender_state",
        client_key="client.blender_state",
        origin="local",
        window_key="main",
    )
    requested_named_items = cast(list[JSONValue], with_name.snapshot["items"])
    assert cast(dict[str, JSONValue], requested_named_items[0])["name"] == fake.data.objects[0].name

    type_only = get_state_snapshot(
        "blender.objects",
        _query(fields=["type"]),
        plugin_id="plugin.blender_state",
        client_key="client.blender_state",
        origin="local",
        window_key="main",
    )
    assert "ids" not in type_only.snapshot

    active = get_state_snapshot(
        "blender.activeObject",
        _query(fields=["id", "type", "location", "scale"]),
        plugin_id="plugin.blender_state",
        client_key="client.blender_state",
        origin="local",
        window_key="main",
    )
    assert active.snapshot["item"] == {
        "id": "obj:101",
        "type": "MESH",
        "location": [1.0, 2.0, 3.0],
        "scale": [1.0, 1.0, 1.0],
    }


def test_blender_builtin_key_exception_does_not_relax_plugin_state_keys() -> None:
    assert validate_plugin_state_key("plugin.lowercase_state") == "plugin.lowercase_state"

    with pytest.raises(WebUIProtocolError) as exc:
        validate_plugin_state_key("plugin.camelCaseState")

    assert exc.value.code is WebUIErrorCode.INVALID_QUERY


def test_plugin_state_rejects_blender_only_query_keys() -> None:
    context = create_client_context(plugin_id="plugin.query_keys", client_key="client.query_keys")
    try:
        register_state_provider(
            client_context=context,
            key="plugin.items",
            handler=lambda _query, _context: {"item": {"id": "plugin.items"}},
            schema=StateProviderSchema(
                fields={"id": {"type": "string"}},
                default_fields=("id",),
                permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
            ),
        )

        with pytest.raises(WebUIProtocolError) as exc:
            get_state_snapshot(
                "plugin.items",
                {"id": "obj:101"},
                plugin_id="plugin.query_keys",
                client_key="client.query_keys",
                origin="local",
                window_key="main",
            )
    finally:
        context.unregister()

    assert exc.value.code is WebUIErrorCode.INVALID_QUERY


def test_blender_builtin_state_uninstall_discards_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_blender_state(monkeypatch)

    host_webui_state.uninstall_web_host_builtin_state_providers()

    with pytest.raises(WebUIProtocolError) as exc:
        describe_state(
            "blender.objects",
            plugin_id="plugin.blender_uninstall",
            client_key="client.blender_uninstall",
        )

    assert exc.value.code is WebUIErrorCode.STATE_NOT_FOUND


def test_blender_builtin_state_install_failure_rolls_back_partial_stage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    registered = 0

    def register_state_for_test(**_kwargs: object) -> None:
        nonlocal registered
        registered += 1
        calls.append(f"register.state:{registered}")
        if registered == 2:
            raise RuntimeError("state registration failed")

    def cleanup_transactions(*, flush: bool) -> None:
        calls.append(f"cleanup.transactions:{flush}")

    monkeypatch.setattr(host_webui_state, "_installed", False)
    monkeypatch.setattr(host_webui_state, "_install_pending", False)
    monkeypatch.setattr(host_webui_state, "register_builtin_state_provider", register_state_for_test)
    monkeypatch.setattr(
        host_webui_state,
        "cancel_all_interaction_transform_transactions",
        cleanup_transactions,
    )
    monkeypatch.setattr(
        host_webui_state,
        "uninstall_blender_webui_state_watchers",
        lambda: calls.append("cleanup.watchers"),
    )
    monkeypatch.setattr(
        host_webui_state,
        "unregister_interaction_transform_undo_operator",
        lambda: calls.append("cleanup.undo"),
    )
    monkeypatch.setattr(
        host_webui_state,
        "discard_interaction_transform_backend",
        lambda: calls.append("cleanup.transform_backend"),
    )
    monkeypatch.setattr(
        host_webui_state,
        "discard_builtin_webui_actions",
        lambda: calls.append("cleanup.actions"),
    )
    monkeypatch.setattr(
        host_webui_state,
        "discard_builtin_state_providers",
        lambda: calls.append("cleanup.states"),
    )

    with pytest.raises(RuntimeError, match="state registration failed"):
        host_webui_state.install_web_host_builtin_state_providers()

    assert calls == [
        "register.state:1",
        "register.state:2",
        "cleanup.transactions:True",
        "cleanup.watchers",
        "cleanup.undo",
        "cleanup.transform_backend",
        "cleanup.actions",
        "cleanup.states",
    ]
    assert host_webui_state._installed is False
    assert host_webui_state._install_pending is False


def test_delete_operator_partial_registration_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _FakeBpyEnvironment()
    monkeypatch.setattr(environment, "load_bpy_module", lambda: env.module)
    monkeypatch.setattr(backend_actions, "_operator_class", None)
    register = env.utils.register_class

    def register_then_fail(cls: type[object]) -> None:
        register(cls)
        raise ValueError("Registration interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(env.utils, "register_class", register_then_fail)
        with pytest.raises(RuntimeError, match="register the object delete operator"):
            host_webui_state.install_web_host_builtin_state_providers()
    assert not env.utils.active
    assert not host_webui_state.web_host_builtin_state_cleanup_pending()
    backend_actions.register_object_delete_operator()
    assert len(env.utils.active) == 1
    backend_actions.unregister_object_delete_operator()
    assert not env.utils.active


def test_interaction_undo_operator_retains_failed_cleanup_for_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registered = False
    bpy = type("FakeBpy", (), {"types": type("FakeTypes", (), {"Operator": object})})()

    def register_class(_cls: type[object]) -> None:
        nonlocal registered
        registered = True

    def fail_unregister(_cls: type[object]) -> None:
        raise RuntimeError("undo cleanup failed")

    def undo_operator(_bpy: object) -> object | None:
        return (lambda: None) if registered else None

    def is_registered(_cls: type[object]) -> bool:
        return registered

    monkeypatch.setattr(backend_interaction_transform, "_undo_operator_class", None)
    monkeypatch.setattr(backend_interaction_transform, "_undo_operator_registered", False)
    monkeypatch.setattr(backend_interaction_transform, "_require_bpy_for_interaction", lambda: bpy)
    monkeypatch.setattr(backend_interaction_transform, "_undo_operator", undo_operator)
    monkeypatch.setattr(backend_interaction_transform, "register_blender_class", register_class)
    monkeypatch.setattr(backend_interaction_transform, "unregister_blender_class", fail_unregister)
    monkeypatch.setattr(
        backend_interaction_transform,
        "is_blender_class_registered",
        is_registered,
    )

    assert backend_interaction_transform.register_interaction_transform_undo_operator() is True

    with pytest.raises(RuntimeError, match="undo cleanup failed"):
        backend_interaction_transform.unregister_interaction_transform_undo_operator()

    assert backend_interaction_transform._undo_operator_registered is True
    assert backend_interaction_transform._undo_operator_class is not None

    def unregister_class(_cls: type[object]) -> None:
        nonlocal registered
        registered = False

    monkeypatch.setattr(backend_interaction_transform, "unregister_blender_class", unregister_class)
    backend_interaction_transform.unregister_interaction_transform_undo_operator()

    assert backend_interaction_transform._undo_operator_registered is False
    assert backend_interaction_transform._undo_operator_class is None


def test_blender_state_watcher_install_rejects_missing_required_handler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(webui_state_watchers, "_depsgraph_handler", None)
    monkeypatch.setattr(webui_state_watchers, "_load_post_handler", None)
    monkeypatch.setattr(webui_state_watchers, "_timer_installed", False)
    monkeypatch.setattr(webui_state_watchers, "load_bpy_module", lambda: object())

    def missing_handler(
        _handler_name: str,
        _callback: Callable[..., None],
        *,
        persistent: bool = False,
    ) -> None:
        del persistent
        return None

    monkeypatch.setattr(webui_state_watchers, "append_app_handler", missing_handler)

    with pytest.raises(RuntimeError, match="depsgraph state watcher is unavailable"):
        webui_state_watchers.install_blender_webui_state_watchers(
            lambda _keys: None,
            dirty_fingerprints=lambda _bpy, _targets: (),
            depsgraph_state_keys=(),
            state_keys=(),
        )

    assert webui_state_watchers._depsgraph_handler is None
    assert webui_state_watchers._load_post_handler is None
    assert webui_state_watchers._timer_installed is False


def test_blender_state_watcher_cleanup_retains_only_failed_resource(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def depsgraph_handler() -> None:
        return None

    def load_post_handler() -> None:
        return None

    def mark_dirty(_keys: tuple[str, ...]) -> None:
        return None

    def timer_is_registered(_callback: Callable[[], float | None]) -> bool:
        return True

    def remove_remaining_handler(_name: str, _callback: Callable[..., None]) -> None:
        return None

    attempts: list[str] = []

    monkeypatch.setattr(webui_state_watchers, "_depsgraph_handler", depsgraph_handler)
    monkeypatch.setattr(webui_state_watchers, "_load_post_handler", load_post_handler)
    monkeypatch.setattr(webui_state_watchers, "_timer_installed", True)
    monkeypatch.setattr(webui_state_watchers, "_dirty_callback", mark_dirty)

    def remove_handler(handler_name: str, _callback: Callable[..., None]) -> None:
        attempts.append(handler_name)
        if handler_name == "depsgraph_update_post":
            raise RuntimeError("depsgraph cleanup failed")

    def unregister_watcher_timer(_callback: Callable[[], float | None]) -> None:
        attempts.append("timer")

    monkeypatch.setattr(webui_state_watchers, "remove_app_handler", remove_handler)
    monkeypatch.setattr(webui_state_watchers, "is_timer_registered", timer_is_registered)
    monkeypatch.setattr(webui_state_watchers, "unregister_timer", unregister_watcher_timer)

    with pytest.raises(RuntimeError, match="depsgraph cleanup failed"):
        webui_state_watchers.uninstall_blender_webui_state_watchers()

    assert attempts == ["depsgraph_update_post", "load_post", "timer"]
    assert webui_state_watchers._depsgraph_handler is depsgraph_handler
    assert webui_state_watchers._load_post_handler is None
    assert webui_state_watchers._timer_installed is False
    assert webui_state_watchers._dirty_callback is not None

    monkeypatch.setattr(webui_state_watchers, "remove_app_handler", remove_remaining_handler)
    webui_state_watchers.uninstall_blender_webui_state_watchers()

    assert webui_state_watchers._depsgraph_handler is None
    assert webui_state_watchers._dirty_callback is None
