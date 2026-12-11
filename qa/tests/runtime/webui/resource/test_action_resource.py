from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from nexus_web.client_context import create_client_context
from nexus_web.contracts.session import WebSessionRequest
from nexus_web.contracts.source import (
    WebSourceInfo,
    WebSourceKind,
)
from nexus_web.public import WebTakenResource
from nexus_web.runtime.session.webui.event_pump import WebUIEventPump
from nexus_web.runtime.webui.action import registry as action_registry
from nexus_web.runtime.webui.action import resource_scope
from nexus_web.runtime.webui.action.builtins import (
    BuiltinActionDispatchResult,
    discard_builtin_webui_actions,
    dispatch_builtin_webui_action,
    register_builtin_webui_action,
)
from nexus_web.runtime.webui.action.registry import (
    WebUIActionContext,
    WebUIActionDispatchContext,
    discard_webui_request_budgets,
    dispatch_webui_action,
)
from nexus_web.runtime.webui.bridge import create_webui_bridge
from nexus_web.runtime.webui.budget import RATE_LIMIT_PER_WINDOW
from nexus_web.runtime.webui.helper_event import WebUIHelperEvent
from nexus_web.runtime.webui.protocol import WebUIActionRequest
from nexus_web.runtime.webui.protocol_base import (
    JSONValue,
    WebUIErrorCode,
    WebUIProtocolError,
    encode_base64_json,
)
from nexus_web.runtime.webui.resource.ledger import WebResourceLedger
from nexus_web.runtime.webui.resource.types import WebResourceBinding
from nexus_web.runtime.webui.state.guard import ValidatedStateGuard
from nexus_web.runtime.webui.state.registry import StateProviderSchema
from qa.tests._webui_tokens import (
    NEXUS_WEB_ACTION_PLUGIN_CALL,
    NEXUS_WEB_RESOURCE_WRITE,
    NEXUS_WEB_STATE_PLUGIN_READ,
)
from qa.tests.runtime.webui._protocol_fakes import (
    WebSessionStore,
    _action_request,
    _decode_host_message_batch,
    _decode_last_action_response,
    _decode_last_webui_response,
    _FakeWebUIHelper,
    _state_request,
    _webui_session_request,
)
from qa.tests.runtime.webui._session_host_port_fake import FakeWebSessionHostPort


def _dispatch_context(
    *,
    plugin_id: str,
    client_key: str,
    session_id: str,
    document_id: str,
    surface_id: str,
    browser_state_key: str = "runtime/default",
) -> WebUIActionDispatchContext:
    return WebUIActionDispatchContext(
        plugin_id=plugin_id,
        client_key=client_key,
        session_id=session_id,
        document_id=document_id,
        surface_id=surface_id,
        browser_state_key=browser_state_key,
        window_key="main",
        origin="local_plugin:file:///tmp/index.html",
    )


def test_webui_event_pump_action_context_exposes_window_key_and_resource() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_action",
            client_key="client.webui_action",
            window_key="main",
        )
    )
    assert session.document_id is not None
    seen_contexts: list[WebUIActionContext] = []
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload
            seen_contexts.append(action_context)
            return {"window_key": action_context.window_key}

        bridge.action("demo.echo", handler)
        helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=1,
                    kind="ordered",
                    payload=encode_base64_json(
                        {
                            "protocolVersion": 1,
                            "messageType": "request",
                            "channel": "action",
                            "method": "action.call",
                            "requestId": "request-main",
                            "sessionId": session.session_id,
                            "documentId": session.document_id,
                            "name": "demo.echo",
                            "payload": {"ok": True},
                        }
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)

        assert count == 1
        assert len(helper.sent_page_data) == 1
        assert seen_contexts == [WebUIActionContext(origin="local_plugin:file:///tmp/index.html", window_key="main")]
        assert callable(seen_contexts[0].resource.take)
        assert not hasattr(seen_contexts[0], "session_id")
        assert not hasattr(seen_contexts[0], "document_id")
        assert not hasattr(seen_contexts[0], "surface_id")
    finally:
        context.unregister()


def test_webui_plugin_action_rejects_builtin_blender_namespace() -> None:
    context = create_client_context(plugin_id="plugin.webui_reserved_action", client_key="client.webui_reserved_action")
    try:
        bridge = create_webui_bridge(context)
        with pytest.raises(WebUIProtocolError) as exc_info:
            bridge.action("blender.object.select", lambda payload, action_context: {"ok": True})

        assert exc_info.value.code == WebUIErrorCode.INVALID_PARAMS
    finally:
        context.unregister()


def test_webui_action_resource_scope_cleans_when_handler_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin_id = "plugin.webui_scope_cleanup"
    client_key = "client.webui_scope_cleanup"
    session_id = "session.webui_scope_cleanup"
    document_id = "document.webui_scope_cleanup"

    class _FakeActionResourceScope:
        def __init__(self, **kwargs: object) -> None:
            del kwargs
            self.cleaned = False
            created_scopes.append(self)

        def take(self, resource_id: str) -> WebTakenResource:
            return WebTakenResource(
                resource_id=resource_id,
                path=tmp_path / "upload.bin",
                mime="image/png",
                byte_length=7,
            )

        def cleanup(self) -> None:
            self.cleaned = True

    created_scopes: list[_FakeActionResourceScope] = []
    monkeypatch.setattr(action_registry, "WebUIActionResourceScope", _FakeActionResourceScope)
    context = create_client_context(plugin_id=plugin_id, client_key=client_key)
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload
            action_context.resource.take("upload.cleanup")
            raise RuntimeError("boom")

        bridge.action("plugin.fail_after_take", handler)
        result = dispatch_webui_action(
            context=_dispatch_context(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id="surface.webui_scope_cleanup",
            ),
            request=WebUIActionRequest(
                request_id="request-scope-cleanup",
                session_id=session_id,
                document_id=document_id,
                name="plugin.fail_after_take",
                payload={},
            ),
        )

        assert result.response.error is not None
        assert result.response.error["code"] == WebUIErrorCode.HANDLER_FAILED.value
        assert len(created_scopes) == 1
        assert created_scopes[0].cleaned
    finally:
        context.unregister()


def test_webui_action_resource_scope_deletes_taken_file_when_handler_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    plugin_id = "plugin.webui_scope_file_cleanup"
    client_key = "client.webui_scope_file_cleanup"
    session_id = "session.webui_scope_file_cleanup"
    document_id = "document.webui_scope_file_cleanup"
    surface_id = "surface.webui_scope_file_cleanup"
    browser_state_key = "runtime/default"
    ledger = WebResourceLedger(cache_root=tmp_path / "resources", store={})
    binding = WebResourceBinding(
        plugin_id=plugin_id,
        client_key=client_key,
        window_key="main",
        session_id=session_id,
        document_id=document_id,
        surface_id=surface_id,
        browser_state_key=browser_state_key,
        connection_epoch=1,
    )
    issue = ledger.issue_upload(binding=binding, byte_length=7, mime="image/png")
    issue.data_path.write_bytes(b"PNGDATA")
    issue.manifest_path.unlink()
    taken_paths: list[Path] = []

    class _LedgerBackedActionResourceScope(resource_scope.WebUIActionResourceScope):
        def __init__(
            self,
            *,
            plugin_id: str,
            client_key: str,
            session_id: str,
            document_id: str,
            surface_id: str | None,
            browser_state_key: str,
            connection_epoch: int,
            window_key: str | None,
            allow_take: bool = False,
        ) -> None:
            super().__init__(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id=surface_id,
                browser_state_key=browser_state_key,
                connection_epoch=connection_epoch,
                window_key=window_key,
                allow_take=allow_take,
                ledger=ledger,
            )

    monkeypatch.setattr(action_registry, "WebUIActionResourceScope", _LedgerBackedActionResourceScope)
    context = create_client_context(plugin_id=plugin_id, client_key=client_key)
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload
            taken = action_context.resource.take(issue.resource_id)
            taken_paths.append(taken.path)
            raise RuntimeError("boom")

        bridge.action(
            "plugin.fail_after_take",
            handler,
            permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
            state_guard_keys=("plugin.image",),
        )
        result = dispatch_webui_action(
            context=_dispatch_context(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id=surface_id,
                browser_state_key=browser_state_key,
            ),
            request=WebUIActionRequest(
                request_id="request-scope-file-cleanup",
                session_id=session_id,
                document_id=document_id,
                name="plugin.fail_after_take",
                payload={
                    "resourceId": issue.resource_id,
                    "targetId": "img:demo",
                    "stateKey": "plugin.image",
                    "canonicalKey": "plugin.image:{}",
                    "subscriptionId": "sub.demo",
                    "snapshotRevision": 1,
                },
            ),
            validate_state_guard=lambda payload, allowed_state_keys: ValidatedStateGuard(
                state_key="plugin.image",
                canonical_key="plugin.image:{}",
                query={},
                member_ids=frozenset({"img:demo"}),
                source="subscription",
            ),
        )

        assert result.response.error is not None
        assert result.response.error["code"] == WebUIErrorCode.HANDLER_FAILED.value
        assert len(taken_paths) == 1
        assert not taken_paths[0].exists()
        assert not issue.data_path.exists()
    finally:
        context.unregister()


def test_webui_action_resource_take_requires_resource_write_permission() -> None:
    plugin_id = "plugin.webui_scope_permission"
    client_key = "client.webui_scope_permission"
    session_id = "session.webui_scope_permission"
    document_id = "document.webui_scope_permission"
    context = create_client_context(plugin_id=plugin_id, client_key=client_key)
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del payload
            action_context.resource.take("upload.denied")
            return {"ok": True}

        bridge.action("plugin.denied_take", handler)
        result = dispatch_webui_action(
            context=_dispatch_context(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id="surface.webui_scope_permission",
            ),
            request=WebUIActionRequest(
                request_id="request-scope-permission",
                session_id=session_id,
                document_id=document_id,
                name="plugin.denied_take",
                payload={},
            ),
        )

        assert result.response.error is not None
        assert result.response.error["code"] == WebUIErrorCode.PERMISSION_DENIED.value
    finally:
        context.unregister()


def test_webui_resource_write_action_can_register_without_state_guard() -> None:
    context = create_client_context(
        plugin_id="plugin.webui_write_guard_optional", client_key="client.webui_write_guard_optional"
    )
    try:
        bridge = create_webui_bridge(context)
        handler = bridge.action(
            "plugin.image_apply",
            lambda payload, action_context: {"ok": True},
            permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
        )

        assert callable(handler)
    finally:
        context.unregister()


def test_webui_resource_write_action_validates_guard_for_trusted_local_document() -> None:
    plugin_id = "plugin.webui_write_trusted_local"
    client_key = "client.webui_write_trusted_local"
    session_id = "session.webui_write_trusted_local"
    document_id = "document.webui_write_trusted_local"
    context = create_client_context(plugin_id=plugin_id, client_key=client_key)
    validator_called = False
    try:
        bridge = create_webui_bridge(context)
        bridge.action(
            "plugin.image_apply",
            lambda payload, action_context: {"ok": True},
            permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
            state_guard_keys=("plugin.image",),
        )

        def validate_state_guard(payload: JSONValue, allowed_state_keys: tuple[str, ...]) -> ValidatedStateGuard:
            nonlocal validator_called
            validator_called = True
            assert allowed_state_keys == ("plugin.image",)
            assert isinstance(payload, dict)
            return ValidatedStateGuard(
                state_key="plugin.image",
                canonical_key="plugin.image:{}",
                query={},
                member_ids=frozenset({"image.1"}),
                source="subscription",
            )

        result = dispatch_webui_action(
            context=_dispatch_context(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id="surface.webui_write_trusted_local",
            ),
            request=WebUIActionRequest(
                request_id="request-write-trusted-local",
                session_id=session_id,
                document_id=document_id,
                name="plugin.image_apply",
                payload={
                    "resourceId": "upload.abc",
                    "stateKey": "plugin.image",
                    "canonicalKey": "plugin.image:{}",
                    "targetId": "image.1",
                },
            ),
            validate_state_guard=validate_state_guard,
        )

        assert result.response.error is None
        assert result.response.result == {"ok": True}
        assert validator_called
    finally:
        context.unregister()


def test_webui_plugin_action_validates_declared_state_guard() -> None:
    plugin_id = "plugin.webui_guarded_action"
    client_key = "client.webui_guarded_action"
    session_id = "session.webui_guarded_action"
    document_id = "document.webui_guarded_action"
    context = create_client_context(plugin_id=plugin_id, client_key=client_key)
    seen_payloads: list[JSONValue] = []
    seen_allowed: list[tuple[str, ...]] = []
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del action_context
            seen_payloads.append(payload)
            return {"ok": True}

        def validate_state_guard(payload: JSONValue, allowed_state_keys: tuple[str, ...]) -> ValidatedStateGuard:
            seen_allowed.append(allowed_state_keys)
            assert isinstance(payload, dict)
            return ValidatedStateGuard(
                state_key="plugin.image",
                canonical_key="plugin.image:{}",
                query={},
                member_ids=frozenset({"img:demo"}),
                source="subscription",
            )

        bridge.action(
            "plugin.image_apply",
            handler,
            permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
            state_guard_keys=("plugin.image",),
        )
        result = dispatch_webui_action(
            context=_dispatch_context(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id="surface.webui_guarded_action",
            ),
            request=WebUIActionRequest(
                request_id="request-guarded-action",
                session_id=session_id,
                document_id=document_id,
                name="plugin.image_apply",
                payload={
                    "resourceId": "upload.abc",
                    "targetId": "img:demo",
                    "stateKey": "plugin.image",
                    "canonicalKey": "plugin.image:{}",
                    "subscriptionId": "sub.demo",
                    "snapshotRevision": 1,
                },
            ),
            validate_state_guard=validate_state_guard,
        )

        assert result.response.error is None
        assert result.response.result == {"ok": True}
        assert seen_allowed == [("plugin.image",)]
        assert seen_payloads == [
            {
                "resourceId": "upload.abc",
                "targetId": "img:demo",
                "stateKey": "plugin.image",
                "canonicalKey": "plugin.image:{}",
                "subscriptionId": "sub.demo",
                "snapshotRevision": 1,
            }
        ]
    finally:
        context.unregister()


def test_webui_plugin_action_accepts_real_plugin_subscription_guard() -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_real_guard",
            client_key="client.webui_real_guard",
        )
    )
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    pump = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort())
    seen_payloads: list[JSONValue] = []
    try:
        bridge = create_webui_bridge(context)
        bridge.state(
            "plugin.demo",
            lambda query, state_context: {"item": {"id": "img:demo", "status": "ready"}},
            schema=StateProviderSchema(
                fields={"id": {"type": "string"}, "status": {"type": "string"}},
                default_fields=("id", "status"),
                permissions=(NEXUS_WEB_STATE_PLUGIN_READ,),
            ),
        )

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del action_context
            seen_payloads.append(payload)
            return {"ok": True}

        bridge.action(
            "plugin.image_apply",
            handler,
            permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
            state_guard_keys=("plugin.demo",),
        )
        subscribe_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=1,
                    kind="ordered",
                    payload=encode_base64_json(
                        _state_request(
                            session=session,
                            request_id="request-real-guard-subscribe",
                            method="state.subscribe",
                            key="plugin.demo",
                            query={"fields": ["id", "status"]},
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )
        assert pump.pump_session(session, subscribe_helper) == 1
        subscribe_response = _decode_last_webui_response(subscribe_helper)
        subscription_id = cast(str, cast(dict[str, JSONValue], subscribe_response["result"])["subscriptionId"])
        host_messages = _decode_host_message_batch(subscribe_helper.sent_page_data[0][1])
        snapshot = cast(dict[str, JSONValue], cast(dict[str, JSONValue], host_messages[0]["payload"])["snapshot"])
        action_helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=2,
                    kind="ordered",
                    payload=encode_base64_json(
                        _action_request(
                            session=session,
                            request_id="request-real-guard-action",
                            name="plugin.image_apply",
                            payload={
                                "resourceId": "upload.real",
                                "targetId": "img:demo",
                                "stateKey": "plugin.demo",
                                "canonicalKey": 'plugin.demo:{"fields":["id","status"]}',
                                "subscriptionId": subscription_id,
                                "snapshotRevision": cast(int, snapshot["snapshotRevision"]),
                            },
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        assert pump.pump_session(session, action_helper) == 1
        response = _decode_last_action_response(action_helper)
    finally:
        context.unregister()

    assert response["ok"] is True
    assert seen_payloads == [
        {
            "resourceId": "upload.real",
            "targetId": "img:demo",
            "stateKey": "plugin.demo",
            "canonicalKey": 'plugin.demo:{"fields":["id","status"]}',
            "subscriptionId": subscription_id,
            "snapshotRevision": 1,
        }
    ]


def test_webui_plugin_action_rejects_failed_state_guard_before_handler() -> None:
    plugin_id = "plugin.webui_guard_rejects"
    client_key = "client.webui_guard_rejects"
    session_id = "session.webui_guard_rejects"
    document_id = "document.webui_guard_rejects"
    context = create_client_context(plugin_id=plugin_id, client_key=client_key)
    called = False
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            nonlocal called
            del payload, action_context
            called = True
            return {"ok": True}

        def validate_state_guard(payload: JSONValue, allowed_state_keys: tuple[str, ...]) -> ValidatedStateGuard:
            del payload, allowed_state_keys
            raise WebUIProtocolError(WebUIErrorCode.RESYNC_REQUIRED, "stale")

        bridge.action(
            "plugin.image_apply",
            handler,
            permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
            state_guard_keys=("plugin.image",),
        )
        result = dispatch_webui_action(
            context=_dispatch_context(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id="surface.webui_guard_rejects",
            ),
            request=WebUIActionRequest(
                request_id="request-guard-rejects",
                session_id=session_id,
                document_id=document_id,
                name="plugin.image_apply",
                payload={"resourceId": "upload.abc", "stateKey": "plugin.image"},
            ),
            validate_state_guard=validate_state_guard,
        )

        assert result.response.error is not None
        assert result.response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
        assert not called
    finally:
        context.unregister()


def test_webui_plugin_action_rejects_resource_write_target_outside_guard() -> None:
    plugin_id = "plugin.webui_guard_target"
    client_key = "client.webui_guard_target"
    session_id = "session.webui_guard_target"
    document_id = "document.webui_guard_target"
    context = create_client_context(plugin_id=plugin_id, client_key=client_key)
    called = False
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            nonlocal called
            del payload, action_context
            called = True
            return {"ok": True}

        bridge.action(
            "plugin.image_apply",
            handler,
            permissions=(NEXUS_WEB_ACTION_PLUGIN_CALL, NEXUS_WEB_RESOURCE_WRITE),
            state_guard_keys=("plugin.image",),
        )
        result = dispatch_webui_action(
            context=_dispatch_context(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id="surface.webui_guard_target",
            ),
            request=WebUIActionRequest(
                request_id="request-guard-target",
                session_id=session_id,
                document_id=document_id,
                name="plugin.image_apply",
                payload={
                    "resourceId": "upload.abc",
                    "targetId": "img:stale",
                    "stateKey": "plugin.image",
                    "canonicalKey": "plugin.image:{}",
                    "subscriptionId": "sub.demo",
                    "snapshotRevision": 1,
                },
            ),
            validate_state_guard=lambda payload, allowed_state_keys: ValidatedStateGuard(
                state_key="plugin.image",
                canonical_key="plugin.image:{}",
                query={},
                member_ids=frozenset({"img:current"}),
                source="subscription",
            ),
        )

        assert result.response.error is not None
        assert result.response.error["code"] == WebUIErrorCode.RESYNC_REQUIRED.value
        assert not called
    finally:
        context.unregister()


@pytest.mark.parametrize(
    "current_url",
    (
        "file:///tmp/index.html?tab=settings",
        "file:///tmp/index.html?tab=settings#panel",
        "file:///tmp/index.html#panel",
    ),
)
def test_webui_action_trusts_local_file_document_state_urls(current_url: str) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        _webui_session_request(
            plugin_id="plugin.webui_query",
            client_key="client.webui_query",
        )
    )
    session = store.update_browser_state(session.session_id, current_url=current_url)
    assert session.document_id is not None
    seen_payloads: list[JSONValue] = []
    context = create_client_context(plugin_id=session.plugin_id, client_key=session.client_key)
    try:
        bridge = create_webui_bridge(context)

        def handler(payload: JSONValue, action_context: WebUIActionContext) -> JSONValue:
            del action_context
            seen_payloads.append(payload)
            return {"accepted": True}

        bridge.action("demo.query_state", handler)
        helper = _FakeWebUIHelper(
            (
                WebUIHelperEvent(
                    sequence=1,
                    kind="ordered",
                    payload=encode_base64_json(
                        _action_request(
                            session=session,
                            request_id="request-query-state",
                            name="demo.query_state",
                            payload={"currentUrl": current_url},
                        )
                    ),
                    surface_id=session.surface_id,
                ),
            )
        )

        count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
        response = _decode_last_action_response(helper)

        assert count == 1
        assert seen_payloads == [{"currentUrl": current_url}]
        assert response["ok"] is True
        assert response["result"] == {"accepted": True}
    finally:
        context.unregister()


def test_webui_builtin_actions_share_request_budget() -> None:
    plugin_id = "plugin.webui_builtin_budget"
    client_key = "client.webui_builtin_budget"
    session_id = "session.webui_builtin_budget"
    document_id = "document.webui_builtin_budget"
    discard_builtin_webui_actions()
    discard_webui_request_budgets(
        plugin_id=plugin_id, client_key=client_key, session_id=session_id, document_id=document_id
    )

    def handler(payload: JSONValue, context: object) -> JSONValue:
        del payload, context
        return {"ok": True}

    def validate_state_guard(payload: JSONValue, allowed_state_keys: tuple[str, ...]) -> ValidatedStateGuard:
        del payload, allowed_state_keys
        return ValidatedStateGuard(
            state_key="plugin.guard",
            canonical_key="plugin.guard:{}",
            query={},
            member_ids=frozenset(),
            source="subscription",
        )

    try:
        register_builtin_webui_action(
            name="blender.test_budget",
            handler=handler,
            invalidates=(),
            allowed_state_keys=(),
        )
        responses = [
            dispatch_builtin_webui_action(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id="surface.webui_builtin_budget",
                window_key="main",
                origin="local",
                request=WebUIActionRequest(
                    request_id=f"request-builtin-budget-{index}",
                    session_id=session_id,
                    document_id=document_id,
                    name="blender.test_budget",
                    payload={},
                ),
                validate_state_guard=validate_state_guard,
            )
            for index in range(RATE_LIMIT_PER_WINDOW + 1)
        ]
    finally:
        discard_builtin_webui_actions()
        discard_webui_request_budgets(
            plugin_id=plugin_id,
            client_key=client_key,
            session_id=session_id,
            document_id=document_id,
        )

    assert all(response is not None for response in responses)
    last_response = responses[-1]
    assert isinstance(last_response, BuiltinActionDispatchResult)
    assert last_response.response.error is not None
    assert last_response.response.error["code"] == WebUIErrorCode.RATE_LIMITED.value


@pytest.mark.parametrize(
    ("source", "current_url"),
    (
        (
            WebSourceInfo(
                kind=WebSourceKind.REMOTE_URL,
                value="http://127.0.0.1:5173/index.html",
                source_role="dev_server",
            ),
            "http://127.0.0.1:5173/index.html?tab=settings",
        ),
        (
            WebSourceInfo(
                kind=WebSourceKind.REMOTE_URL,
                value="https://example.com/index.html",
                source_role="remote_page",
            ),
            "https://example.com/index.html?tab=settings",
        ),
    ),
)
def test_webui_action_rejects_untrusted_document_urls(source: WebSourceInfo, current_url: str) -> None:
    store = WebSessionStore()
    session = store.create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.webui_rejected",
            client_key="client.webui_rejected",
            source=source,
        )
    )
    session = store.update_browser_state(session.session_id, current_url=current_url)
    assert session.document_id is not None
    helper = _FakeWebUIHelper(
        (
            WebUIHelperEvent(
                sequence=1,
                kind="ordered",
                payload=encode_base64_json(
                    _action_request(
                        session=session,
                        request_id="request-rejected",
                        name="demo.rejected",
                        payload={"currentUrl": current_url},
                    )
                ),
                surface_id=session.surface_id,
            ),
        )
    )

    count = WebUIEventPump(session_store=store, host_port=FakeWebSessionHostPort()).pump_session(session, helper)
    response = _decode_last_action_response(helper)
    error = cast(dict[str, JSONValue], response["error"])

    assert count == 1
    assert response["ok"] is False
    assert error["code"] == WebUIErrorCode.ORIGIN_NOT_ALLOWED.value
