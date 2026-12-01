from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

import nexus_web
from nexus_web import (
    WebBridgeActionHandler,
    WebBridgeContext,
    WebErrorKind,
    WebJSONValue,
    WebOperationError,
    WebRuntimeStatus,
    WebStateContext,
    WebStateHandler,
    WebStateQuery,
    WebWindowState,
    bind,
)
from nexus_web.contracts.availability import WebRuntimeAvailability, WebRuntimeAvailabilityStatus
from nexus_web.contracts.browser import WebBrowserOperation, WebBrowserOperationKind
from nexus_web.contracts.session import WebSessionInfo, WebSessionStatus
from nexus_web.host import (
    plan_web_window_session,
)
from nexus_web.provider import hooks as provider_hooks
from nexus_web.provider.codec import ProviderOperationError
from nexus_web.provider.local_clients import require_provider_client
from nexus_web.runtime.webui import bridge as bridge_module
from nexus_web.runtime.webui.action.registry import (
    WebUIActionDispatchContext,
    WebUIActionDispatchResult,
    dispatch_webui_action,
)
from nexus_web.runtime.webui.event_dispatch import event_subscription_count, handle_event_request
from nexus_web.runtime.webui.protocol import WebUIActionRequest, WebUIEventRequest
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode, WebUIProtocolError
from nexus_web.runtime.webui.resource import ledger as ledger_module
from qa.tests._webui_tokens import (
    NEXUS_WEB_ACTION_PLUGIN_CALL,
    NEXUS_WEB_RESOURCE_WRITE,
    NEXUS_WEB_STATE_PLUGIN_READ,
)
from qa.tests.contracts._app_fixtures import (
    _install_resource_session,
    _register_window_record,
    _session_from_request,
    _use_web_app_state,
)
from qa.tests.contracts._contract_fixtures import _window_spec


def test_browser_reload_delegates_when_client_owns_window(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.browser",
        client_key="client.browser",
        window_key="main",
    )
    plan = plan_web_window_session(
        plugin_id="plugin.app.browser",
        client_key="client.browser",
        window_key="main",
        spec=_window_spec("main.html"),
        default_root=tmp_path,
    )
    session = _session_from_request(plan.session_request)
    calls: list[WebBrowserOperation] = []

    def dispatch_web_host_browser_operation(operation: WebBrowserOperation) -> WebSessionInfo:
        calls.append(operation)
        return session

    monkeypatch.setattr(
        "nexus_web.host.window.browser.dispatch_web_host_browser_operation",
        dispatch_web_host_browser_operation,
    )
    plugin = bind("plugin.app.browser", client_key="client.browser")

    result = plugin.browser("main").reload()

    assert result == WebWindowState(
        status="running",
        url="main.html",
        title="Main",
        loading=False,
        can_go_back=False,
        can_go_forward=True,
        error=None,
        message="running",
    )
    assert calls == [
        WebBrowserOperation(
            plugin_id="plugin.app.browser",
            window_key="main",
            kind=WebBrowserOperationKind.RELOAD,
        )
    ]
    plugin.dispose()


def test_browser_state_hides_internal_lifecycle_status(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.browser_status",
        client_key="client.browser_status",
        window_key="main",
    )
    plan = plan_web_window_session(
        plugin_id="plugin.app.browser_status",
        client_key="client.browser_status",
        window_key="main",
        spec=_window_spec("main.html"),
        default_root=tmp_path,
    )
    session = _session_from_request(plan.session_request, status=WebSessionStatus.STARTING_HELPER)

    def dispatch_web_host_browser_operation(operation: WebBrowserOperation) -> WebSessionInfo:
        assert operation == WebBrowserOperation(
            plugin_id="plugin.app.browser_status",
            window_key="main",
            kind=WebBrowserOperationKind.STATE,
        )
        return session

    monkeypatch.setattr(
        "nexus_web.host.window.browser.dispatch_web_host_browser_operation",
        dispatch_web_host_browser_operation,
    )
    plugin = bind("plugin.app.browser_status", client_key="client.browser_status")

    result = plugin.browser("main").state()

    assert result.status == "opening"
    assert "helper" not in result.status
    assert "slot" not in result.status
    plugin.dispose()


def test_browser_control_converts_internal_runtime_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    _register_window_record(
        tmp_path,
        plugin_id="plugin.app.browser_runtime_error",
        client_key="client.browser_runtime_error",
        window_key="main",
    )

    def dispatch_web_host_browser_operation(operation: WebBrowserOperation) -> WebSessionInfo:
        assert operation == WebBrowserOperation(
            plugin_id="plugin.app.browser_runtime_error",
            window_key="main",
            kind=WebBrowserOperationKind.RELOAD,
        )
        raise RuntimeError("browser failed internally")

    monkeypatch.setattr(
        "nexus_web.host.window.browser.dispatch_web_host_browser_operation",
        dispatch_web_host_browser_operation,
    )
    plugin = bind("plugin.app.browser_runtime_error", client_key="client.browser_runtime_error")

    with pytest.raises(WebOperationError) as exc:
        plugin.browser("main").reload()
    assert exc.value.kind is WebErrorKind.INTERNAL_ERROR
    assert str(exc.value) == "Nexus Web operation failed."
    plugin.dispose()


def test_runtime_availability_probe_hides_internal_status(monkeypatch: pytest.MonkeyPatch) -> None:
    def probe_web_runtime_availability() -> WebRuntimeAvailability:
        return WebRuntimeAvailability(
            available=False,
            status=WebRuntimeAvailabilityStatus.NATIVE_BRIDGE_PREPARING,
            reason="preparing internal bridge",
        )

    monkeypatch.setattr("nexus_web.availability.probe_web_runtime_availability", probe_web_runtime_availability)

    result = nexus_web.probe_web_runtime_availability()

    assert result == WebRuntimeStatus(
        available=False,
        status="preparing",
        reason="Nexus UI Web is preparing. Try again shortly.",
        hint="Wait for Web to finish preparing, then retry.",
        can_retry=True,
    )
    assert "native" not in result.status
    assert "helper" not in result.status


def test_runtime_availability_require_raises_public_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def probe_web_runtime_availability() -> WebRuntimeAvailability:
        return WebRuntimeAvailability(
            available=False,
            status=WebRuntimeAvailabilityStatus.RUNTIME_PACKAGE_MISSING,
            reason="runtime package missing",
        )

    monkeypatch.setattr("nexus_web.availability.probe_web_runtime_availability", probe_web_runtime_availability)

    with pytest.raises(WebOperationError, match="Nexus UI Web runtime is missing.") as exc:
        nexus_web.require_web_runtime_available()

    assert exc.value.kind is WebErrorKind.RUNTIME_MISSING


def test_bridge_reuses_web_client_context(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge", client_key="client.bridge")

    first = plugin.bridge()
    second = plugin.bridge()

    assert second is first
    plugin.dispose()


def test_bridge_dispose_allows_recreating_facade(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_recreate", client_key="client.bridge_recreate")

    first = plugin.bridge()
    first.dispose()
    with pytest.raises(WebOperationError, match="disposed"):
        first.remove_action("demo.recreated")
    second = plugin.bridge()

    assert second is not first
    second.action("demo.recreated", lambda payload, context: {"window_key": context.window_key})
    with pytest.raises(WebOperationError, match="disposed"):
        first.remove_action("demo.recreated")
    first.dispose()

    result = _dispatch_bridge_button(plugin)
    assert result.response.result == {"window_key": "main"}
    plugin.dispose()


def _dispatch_bridge_button(plugin: nexus_web.WebPlugin) -> WebUIActionDispatchResult:
    dispatch = WebUIActionDispatchContext(
        plugin_id=plugin.plugin_id,
        client_key=plugin.client_key,
        session_id="session-recreated",
        document_id="document-recreated",
        surface_id="surface-recreated",
        browser_state_key="plugin/default",
        window_key="main",
        origin="local_plugin:file:///tmp/index.html",
    )
    return dispatch_webui_action(
        context=dispatch,
        request=WebUIActionRequest(
            request_id="request-recreated",
            session_id=dispatch.session_id,
            document_id=dispatch.document_id,
            name="demo.recreated",
            payload=None,
        ),
    )


@pytest.mark.parametrize("cleanup_reached_owner", [False, True])
def test_bridge_stops_work_while_disposal_needs_retry(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest, cleanup_reached_owner: bool
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_retry")
    bridge = plugin.bridge()
    calls: list[str] = []

    def old_button(_payload: WebJSONValue, _context: WebBridgeContext) -> WebJSONValue:
        calls.append("old")
        return "old"

    bridge.action("demo.recreated", old_button)
    send = provider_hooks.call_provider_endpoint

    def interrupted(endpoint: provider_hooks.ProviderEndpoint, operation: str, payload: object = ()) -> object:
        if operation != "bridge_dispose":
            return send(endpoint, operation, payload)
        if cleanup_reached_owner:
            send(endpoint, operation, payload)
        raise RuntimeError("interrupted cleanup")

    with monkeypatch.context() as failing:
        failing.setattr(provider_hooks, "call_provider_endpoint", interrupted)
        with pytest.raises(RuntimeError, match="interrupted cleanup"):
            bridge.dispose()
    assert plugin.bridge() is bridge
    assert _dispatch_bridge_button(plugin).response.error is not None
    assert calls == []
    with pytest.raises(WebOperationError) as rejected:
        bridge.action("demo.delayed", old_button)
    assert rejected.value.kind is WebErrorKind.NOT_FOUND
    bridge.dispose()
    current = plugin.bridge()
    current.action("demo.recreated", lambda _payload, _context: "current")
    bridge.dispose()
    assert _dispatch_bridge_button(plugin).response.result == "current"
    plugin.dispose()


def test_disposed_bridge_rejects_saved_registrations_and_subfacades(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_handles")
    old = plugin.bridge()
    register_action = cast(Callable[[WebBridgeActionHandler], WebBridgeActionHandler], old.action("demo.saved"))
    fields: dict[str, nexus_web.WebStateFieldSchema] = {"id": {"type": "string"}}
    register_state = cast(Callable[[WebStateHandler], WebStateHandler], old.state("plugin.saved", fields=fields))
    state, event, resource = old.state, old.event, old.resource
    old.dispose()
    current = plugin.bridge()

    for operation in (
        lambda: old.action("demo.direct", lambda payload, _context: payload),
        lambda: register_action(lambda payload, _context: payload),
        lambda: register_state(lambda _query, _context: {"item": {"id": "old"}}),
        lambda: state.invalidate("plugin.saved"),
        lambda: event.emit("plugin.saved"),
        lambda: resource.bytes("demo.saved", data=b"old", mime="application/octet-stream"),
    ):
        with pytest.raises(WebOperationError, match="disposed") as rejected:
            operation()
        assert rejected.value.kind is WebErrorKind.NOT_FOUND
    current.action("demo.saved", lambda payload, _context: payload)
    current.state("plugin.saved", lambda _query, _context: {"item": {"id": "current"}}, fields=fields)
    plugin.dispose()


@pytest.mark.parametrize("retry_with_client_dispose", [False, True])
def test_bridge_retains_cleanup_after_resource_unlink_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    retry_with_client_dispose: bool,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_cleanup", client_key="client.bridge_cleanup")
    session, ledger = _install_resource_session(
        monkeypatch, tmp_path, plugin_id=plugin.plugin_id, client_key=plugin.client_key
    )
    monkeypatch.setattr(ledger_module, "get_web_resource_ledger", lambda: ledger)
    bridge = plugin.bridge()
    for key in ("demo.blocked", "demo.removable"):
        bridge.resource.bytes(key, data=b"test", mime="application/octet-stream")
    other = ledger.register_bytes(
        binding=replace(ledger_module.binding_from_session(session), client_key="client.other"),
        resource_id="demo.other",
        kind="binary",
        mime="application/octet-stream",
        data=b"other",
    )
    owner_context = require_provider_client(plugin._client_context.client_instance_id)
    owner_bridge = bridge_module.create_webui_bridge(owner_context)
    blocked_path, removable_path = sorted(set(ledger.data_dir.iterdir()) - {other.data_path})
    unlink = ledger_module.unlink_if_present
    transform_cleanups: list[tuple[str, str]] = []
    failed_unlinks = 0
    blocked = True

    def unlink_with_failure(path: Path) -> None:
        nonlocal failed_unlinks
        if path == blocked_path and blocked:
            failed_unlinks += 1
            assert bridge_module.create_webui_bridge(owner_context) is owner_bridge
            with pytest.raises(WebUIProtocolError, match="cleanup is in progress"):
                owner_bridge.dispose()
            if failed_unlinks == 1:
                with pytest.raises(WebOperationError):
                    bridge.event.emit("plugin.toast")
                with pytest.raises(WebUIProtocolError, match="closed"):
                    owner_bridge.action("demo.during_cleanup", lambda payload, _context: payload)
            raise PermissionError("injected resource unlink failure")
        unlink(path)

    def discard_transform(*, plugin_id: str, client_key: str) -> None:
        transform_cleanups.append((plugin_id, client_key))

    monkeypatch.setattr(ledger_module, "unlink_if_present", unlink_with_failure)
    monkeypatch.setattr(bridge_module, "discard_transform_client", discard_transform)
    with pytest.raises(RuntimeError, match="injected resource unlink failure"):
        bridge.dispose()
    assert owner_context.active and plugin.bridge() is bridge
    assert blocked_path.is_file() and not removable_path.exists()
    assert len(ledger._store) == 2
    assert transform_cleanups == [(plugin.plugin_id, plugin.client_key)]

    for use_bridge in (
        lambda: bridge.action("demo.action", lambda payload, _context: payload),
        lambda: bridge.state.invalidate("demo.state"),
        lambda: bridge.resource.bytes("demo.new", data=b"test", mime="application/octet-stream"),
    ):
        with pytest.raises(WebOperationError) as error:
            use_bridge()
        cause = error.value.__cause__
        assert isinstance(cause, ProviderOperationError) and cause.code == WebUIErrorCode.SESSION_CLOSED

    assert session.document_id is not None
    event_response = handle_event_request(
        session=session,
        request=WebUIEventRequest(
            request_id="subscribe-during-retry",
            session_id=session.session_id,
            document_id=session.document_id,
            method="event.subscribe",
            name="plugin.toast",
            subscription_id=None,
        ),
    )
    assert event_response.error is None

    retry = plugin.dispose if retry_with_client_dispose else bridge.dispose
    with pytest.raises(RuntimeError):
        retry()
    assert owner_context.active and failed_unlinks == 2
    assert event_subscription_count(plugin_id=plugin.plugin_id, client_key=plugin.client_key) == 0

    blocked = False
    retry()
    retry()
    assert not blocked_path.exists() and other.data_path.is_file()
    assert len(ledger._store) == 1
    assert transform_cleanups == [(plugin.plugin_id, plugin.client_key)]
    assert owner_context.active == (not retry_with_client_dispose)
    with pytest.raises(WebUIProtocolError) as closed_error:
        owner_bridge.state.remove("demo.state")
    assert closed_error.value.code == WebUIErrorCode.SESSION_CLOSED

    if not retry_with_client_dispose:
        replacement = plugin.bridge()
        assert replacement is not bridge
        replacement.resource.bytes("demo.new", data=b"replacement", mime="application/octet-stream")
        bridge.dispose()
        owner_bridge.dispose()
        assert len(ledger._store) == 2
        plugin.dispose()
        assert len(ledger._store) == 1


def test_bridge_registration_converts_internal_protocol_errors(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_errors", client_key="client.bridge_errors")
    bridge = plugin.bridge()

    with pytest.raises(WebOperationError) as invalid_name:
        bridge.action("Bad Name", lambda payload, context: payload)
    assert invalid_name.value.kind is WebErrorKind.INVALID_INPUT

    bridge.action("demo.duplicate", lambda payload, context: payload)
    with pytest.raises(WebOperationError) as duplicate:
        bridge.action("demo.duplicate", lambda payload, context: payload)
    assert duplicate.value.kind is WebErrorKind.ALREADY_EXISTS

    def handler(payload: WebJSONValue, context: WebBridgeContext) -> WebJSONValue:
        del context
        return payload

    decorator = cast(Callable[[WebBridgeActionHandler], WebBridgeActionHandler], bridge.action("demo.decorated"))
    assert decorator(handler) is handler
    with pytest.raises(WebOperationError) as duplicate_decorator:
        bridge.action("demo.decorated", handler)
    assert duplicate_decorator.value.kind is WebErrorKind.ALREADY_EXISTS
    plugin.dispose()


def test_bridge_state_facade_registers_runtime_provider(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_state", client_key="client.bridge_state")
    bridge = plugin.bridge()

    def provider(query: WebStateQuery, context: WebStateContext) -> WebJSONValue:
        return {
            "item": {
                "id": "plugin.tasks",
                "status": "ready",
                "window": context.window_key,
                "fieldCount": len(query.fields),
            }
        }

    registered = bridge.state(
        "plugin.tasks",
        provider,
        fields={
            "id": {"type": "string"},
            "status": {"type": "string"},
            "window": {"type": "string", "nullable": True},
            "fieldCount": {"type": "number"},
        },
        default_fields=("id", "status", "window", "fieldCount"),
        permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
    )

    from nexus_web.runtime.webui.state.registry import get_state_snapshot

    snapshot = get_state_snapshot(
        "plugin.tasks",
        None,
        plugin_id="plugin.app.bridge_state",
        client_key="client.bridge_state",
        origin="local",
        window_key="main",
    )

    assert registered is provider
    assert snapshot.snapshot["item"] == {
        "id": "plugin.tasks",
        "status": "ready",
        "window": "main",
        "fieldCount": 4,
    }
    bridge.state.invalidate("plugin.tasks")
    plugin.dispose()


def test_bridge_state_preserves_keyword_decorator_defaults(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_state_decorator", client_key="client.bridge_state_decorator")
    bridge = plugin.bridge()

    def provider(query: WebStateQuery, context: WebStateContext) -> WebJSONValue:
        del query, context
        return {"item": {"id": "plugin.decorated"}}

    decorator = cast(
        Callable[[WebStateHandler], WebStateHandler],
        bridge.state(
            key="plugin.decorated",
            fields={"id": {"type": "string"}},
            default_fields=("id",),
        ),
    )
    registered = decorator(provider)

    from nexus_web.runtime.webui.state.registry import describe_state

    description = describe_state(
        "plugin.decorated",
        plugin_id="plugin.app.bridge_state_decorator",
        client_key="client.bridge_state_decorator",
    )
    states = cast(list[WebJSONValue], description["states"])
    state = cast(dict[str, WebJSONValue], states[0])
    query = cast(dict[str, WebJSONValue], state["query"])

    assert registered is provider
    assert state["shape"] == "item"
    assert state["permissions"] == [NEXUS_WEB_STATE_PLUGIN_READ]
    assert state["sensitivity"] == "safe_metadata"
    assert query["fields"] == ["id"]
    assert query["defaultLimit"] is None
    assert query["maxLimit"] is None
    plugin.dispose()


def test_bridge_state_accepts_declaration_permission_token(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_state_permission", client_key="client.bridge_state_permission")
    bridge = plugin.bridge()

    def provider(query: WebStateQuery, context: WebStateContext) -> WebJSONValue:
        del query, context
        return {"item": {"id": "plugin.secure"}}

    registered = bridge.state(
        "plugin.secure",
        provider,
        fields={"id": {"type": "string"}},
        default_fields=("id",),
        permissions=("nexus_web.state.secret",),
    )

    from nexus_web.runtime.webui.state.registry import describe_state

    description = describe_state(
        "plugin.secure",
        plugin_id="plugin.app.bridge_state_permission",
        client_key="client.bridge_state_permission",
    )

    states = cast(list[WebJSONValue], description["states"])
    state = cast(dict[str, WebJSONValue], states[0])

    assert registered is provider
    assert state["permissions"] == ["nexus_web.state.secret"]
    plugin.dispose()


def test_bridge_action_accepts_declaration_permission_token(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_action_permission", client_key="client.bridge_action_permission")
    bridge = plugin.bridge()

    def action(payload: WebJSONValue, context: WebBridgeContext) -> WebJSONValue:
        del context
        return payload

    registered = bridge.action("demo.secure", action, permissions=("nexus_web.action.secret",))

    result = dispatch_webui_action(
        context=WebUIActionDispatchContext(
            plugin_id="plugin.app.bridge_action_permission",
            client_key="client.bridge_action_permission",
            session_id="session-action-permission",
            document_id="document-action-permission",
            surface_id="surface-action-permission",
            browser_state_key="plugin/default",
            window_key="main",
            origin="local_plugin:file:///tmp/index.html",
        ),
        request=WebUIActionRequest(
            request_id="request-action-permission",
            session_id="session-action-permission",
            document_id="document-action-permission",
            name="demo.secure",
            payload={"ok": True},
        ),
    )

    assert registered is action
    assert result.response.result == {"ok": True}
    plugin.dispose()


def test_bridge_action_forwards_resource_write_state_guard_keys(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_action_guard", client_key="client.bridge_action_guard")
    bridge = plugin.bridge()

    def action(payload: WebJSONValue, context: WebBridgeContext) -> WebJSONValue:
        del payload, context
        return {"ok": True}

    registered = bridge.action(
        "demo.write",
        action,
        permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
        state_guard_keys=("plugin.image",),
    )

    assert registered is action
    plugin.dispose()


def test_bridge_event_facade_emits_and_converts_invalid_names(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> None:
    _use_web_app_state(monkeypatch, request)
    plugin = bind("plugin.app.bridge_event", client_key="client.bridge_event")
    bridge = plugin.bridge()

    bridge.event.emit("plugin.toast", {"message": "Ready"})
    with pytest.raises(WebOperationError) as exc:
        bridge.event.emit("bad event", {"message": "Nope"})

    assert exc.value.kind is WebErrorKind.INVALID_INPUT
    plugin.dispose()
