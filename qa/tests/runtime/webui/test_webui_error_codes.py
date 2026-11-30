from __future__ import annotations

import ast
import re
from typing import cast

import pytest

from nexus_web.build_scripts.generators.embedded_sources import (
    webui_bridge_source,
    webui_interaction_source,
    webui_receiver_source,
)
from nexus_web.runtime.webui.protocol import encode_response, error_response
from nexus_web.runtime.webui.protocol_base import WebUIErrorCode, WebUIProtocolError, decode_base64_json
from qa.tests._paths import REPO_ROOT

_REPO_ROOT = REPO_ROOT
_PYTHON_WEBUI_SOURCES = (
    _REPO_ROOT / "nexus_web/runtime/session/webui/event_pump.py",
    *sorted((_REPO_ROOT / "nexus_web/runtime/webui").rglob("*.py")),
)
_HELPER_WEBUI_BOOTSTRAP_SOURCES = (webui_receiver_source(), webui_bridge_source(), webui_interaction_source())
_HELPER_JS_ERROR_CODE_PATTERNS = (
    re.compile(r"\bmakeError\(\s*['\"]([a-z0-9_]+)['\"]"),
    re.compile(r"\bcode\s*:\s*['\"]([a-z0-9_]+)['\"]"),
    re.compile(r"\berror(?:\.code|\[['\"]code['\"]\])\s*(?:\|\|\s*)?['\"]([a-z0-9_]+)['\"]"),
    re.compile(r"\b(?:var|let|const)\s+[A-Za-z0-9_$]*code[A-Za-z0-9_$]*\s*=\s*['\"]([a-z0-9_]+)['\"]"),
)


def test_webui_error_code_values_are_stable() -> None:
    assert {name: code.value for name, code in WebUIErrorCode.__members__.items()} == {
        "ACTION_NOT_FOUND": "action_not_found",
        "BRIDGE_NOT_READY": "bridge_not_ready",
        "CANCELLED": "cancelled",
        "DUPLICATE_REGISTRATION": "duplicate_registration",
        "HANDLER_FAILED": "handler_failed",
        "INTERNAL_ERROR": "internal_error",
        "INVALID_MESSAGE": "invalid_message",
        "INVALID_PARAMS": "invalid_params",
        "INVALID_QUERY": "invalid_query",
        "ORIGIN_NOT_ALLOWED": "origin_not_allowed",
        "PAYLOAD_TOO_LARGE": "payload_too_large",
        "PERMISSION_DENIED": "permission_denied",
        "PROVIDER_FAILED": "provider_failed",
        "QUERY_TOO_EXPENSIVE": "query_too_expensive",
        "RATE_LIMITED": "rate_limited",
        "RESOURCE_NOT_AVAILABLE": "resource_not_available",
        "RESYNC_REQUIRED": "resync_required",
        "SERIALIZATION_FAILED": "serialization_failed",
        "SESSION_CLOSED": "session_closed",
        "SOURCE_NOT_ALLOWED": "source_not_allowed",
        "STATE_NOT_FOUND": "state_not_found",
        "SUBSCRIPTION_NOT_FOUND": "subscription_not_found",
        "INTERACTION_CONFLICT": "interaction_conflict",
        "INTERACTION_NOT_ACTIVE": "interaction_not_active",
        "INTERACTION_STALE": "interaction_stale",
        "TIMEOUT": "timeout",
        "TRANSPORT_FAILED": "transport_failed",
        "UNSUPPORTED_FEATURE": "unsupported_feature",
    }


def test_webui_error_response_serializes_error_code_value() -> None:
    response = error_response(
        request_id="request.main",
        session_id="session.main",
        document_id="document.main",
        channel="action",
        method="action.call",
        code=WebUIErrorCode.ORIGIN_NOT_ALLOWED,
        message="Origin denied.",
    )

    decoded = decode_base64_json(encode_response(response))

    assert isinstance(decoded, dict)
    error = decoded.get("error")
    assert isinstance(error, dict)
    assert error.get("code") == "origin_not_allowed"


def test_webui_error_response_rejects_string_code() -> None:
    with pytest.raises(TypeError):
        error_response(
            request_id="request.main",
            session_id="session.main",
            document_id="document.main",
            channel="action",
            method="action.call",
            code=cast(WebUIErrorCode, "origin_not_allowed"),
            message="Origin denied.",
        )


def test_webui_protocol_error_coerces_registered_string_code() -> None:
    exc = WebUIProtocolError("invalid_message", "Invalid.")

    assert exc.code is WebUIErrorCode.INVALID_MESSAGE


def test_webui_protocol_error_rejects_unregistered_string_code() -> None:
    with pytest.raises(ValueError):
        WebUIProtocolError("custom_error", "Custom.")


def test_python_webui_error_call_sites_use_error_code_enum() -> None:
    violations: list[str] = []
    for path in _PYTHON_WEBUI_SOURCES:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            call_name = _call_name(node)
            if call_name == "WebUIProtocolError" and _first_arg_is_string_literal(node):
                violations.append(f"{path.relative_to(_REPO_ROOT)}:{node.lineno}: WebUIProtocolError string code")
            if call_name == "error_response" and _code_keyword_is_string_literal(node):
                violations.append(f"{path.relative_to(_REPO_ROOT)}:{node.lineno}: {call_name} string code")

    assert not violations, "\n".join(violations)


def test_helper_js_local_error_codes_are_registered() -> None:
    discovered: set[str] = set()
    for source in _HELPER_WEBUI_BOOTSTRAP_SOURCES:
        discovered.update(_helper_js_error_codes(source))

    assert discovered == {
        WebUIErrorCode.CANCELLED.value,
        WebUIErrorCode.INTERNAL_ERROR.value,
        WebUIErrorCode.INVALID_MESSAGE.value,
        WebUIErrorCode.INVALID_PARAMS.value,
        WebUIErrorCode.PAYLOAD_TOO_LARGE.value,
        WebUIErrorCode.RATE_LIMITED.value,
        WebUIErrorCode.RESOURCE_NOT_AVAILABLE.value,
        WebUIErrorCode.SESSION_CLOSED.value,
        WebUIErrorCode.TIMEOUT.value,
        WebUIErrorCode.TRANSPORT_FAILED.value,
    }


def _helper_sdk_source() -> str:
    return webui_bridge_source() + webui_interaction_source()


def test_helper_sdk_automatically_readies() -> None:
    sdk_source = _helper_sdk_source()

    assert "publish(window, 'whenNexusWebUIReady', function() { return ready(); });" in sdk_source
    assert "window.whenNexusWebUIReady = ready();" not in sdk_source
    assert "function requireReady()" not in sdk_source
    assert "function bootstrap()" in sdk_source
    assert "pending.size + readyWaiters + retryWaiters >= 31" in sdk_source
    assert "return result.then(currentResult).finally" in sdk_source
    assert "ready().catch(function() {});" in sdk_source


def test_helper_sdk_routes_state_error_frames_to_subscriptions() -> None:
    sdk_source = _helper_sdk_source()

    assert "deliverStateError" in sdk_source
    assert "unsubscribeHostRecord(record)" in sdk_source
    assert "envelope.kind !== 'state.snapshot' && envelope.kind !== 'state.error'" in sdk_source
    assert "payload.__kind === 'state.error'" in sdk_source


def test_helper_sdk_uses_host_canonical_key_for_subscription_refcount() -> None:
    sdk_source = _helper_sdk_source()

    assert "function bindHostSubscription(record, subscriptionId, canonicalKey)" in sdk_source
    assert "function resolveSubscriptionRecord(record)" in sdk_source
    assert "record.mergedInto = existing" in sdk_source
    assert "var activeRecord = resolveSubscriptionRecord(record);" in sdk_source
    assert "existing.hostRefCount = Math.max(1, existing.hostRefCount || 0) + movedHostRefCount;" in sdk_source
    assert "return unsubscribeHostRecord(activeRecord, options, releaseLocal);" in sdk_source
    assert "count -= 1;" in sdk_source
    assert "return count > 0 ? releaseNext() : result;" in sdk_source
    assert "subscriptionsByLocalKey.set(canonicalKey, existing)" in sdk_source
    assert "result && result.canonicalKey" in sdk_source


def test_helper_sdk_does_not_expose_document_identity_on_public_objects() -> None:
    sdk_source = _helper_sdk_source()

    bridge_start = sdk_source.index("var bridge = {")
    bridge_end = sdk_source.index("publish(window, '__nexusWebUI'", bridge_start)
    interaction_start = sdk_source.index("publish(interactionApi, 'transform', {")
    interaction_end = sdk_source.index("publish(interactionApi, '__nexusTransformDispose'", interaction_start)

    assert "sessionId:" not in sdk_source[bridge_start:bridge_end]
    assert "documentId:" not in sdk_source[bridge_start:bridge_end]
    assert "sessionId:" not in sdk_source[interaction_start:interaction_end]
    assert "documentId:" not in sdk_source[interaction_start:interaction_end]


def test_helper_sdk_produces_reconnected_lifecycle_event() -> None:
    sdk_source = _helper_sdk_source()

    assert "reconnected" in sdk_source
    assert "function scheduleReconnect(payload)" in sdk_source
    assert "function resubscribeActiveRecords()" in sdk_source
    assert "function clearHostBindingsForReconnect()" in sdk_source
    assert "connectionEpoch" in sdk_source


def test_helper_sdk_filters_lifecycle_messages_by_connection_epoch() -> None:
    sdk_source = _helper_sdk_source()

    assert "function lifecycleEpoch(payload)" in sdk_source
    assert "WebUI ready response rolled back connection epoch." in sdk_source
    assert "function acceptsDisconnectedLifecycle(payload)" in sdk_source
    assert "if (epoch !== null) { config.connectionEpoch = epoch; }" in sdk_source
    assert "return !Number.isFinite(current) || epoch > current;" in sdk_source
    assert "function acceptsTerminalLifecycle(payload)" in sdk_source
    assert "return !Number.isFinite(current) || epoch >= current;" in sdk_source
    assert "if (!acceptsDisconnectedLifecycle(payload)) {" in sdk_source
    assert "if (!acceptsTerminalLifecycle(payload)) {" in sdk_source
    assert "recordHostMessageDrop(envelope, 'stale_epoch');" in sdk_source


def test_helper_sdk_exposes_event_on_and_disposable_lifecycle_handles() -> None:
    sdk_source = _helper_sdk_source()

    assert "function eventOn(name, handler, options)" in sdk_source
    assert "request('event', 'event.subscribe'" in sdk_source
    assert "releaseHostSubscription('event', subscriptionId, options, onAccepted)" in sdk_source
    assert "request(channel, channel + '.unsubscribe'" in sdk_source
    assert "['event', onEventMessage]" in sdk_source
    assert "window.registerHostMessageHandler(binding[0], binding[1]);" in sdk_source
    assert "event: { on: eventOn }" in sdk_source
    assert "function makeReleaseObject(release)" in sdk_source
    assert "lifecycle: { on: lifecycleOn }" in sdk_source


def test_helper_platform_controllers_use_shared_webui_sdk_scripts() -> None:
    renderer_source = (_REPO_ROOT / "nexus_web/cef/helper_src/common/surface/webui_renderer_context.cc").read_text(
        encoding="utf-8"
    )

    assert not (_REPO_ROOT / "nexus_web/cef/helper_src/common/surface/webui_script.cc").exists()
    assert "BuildWebUIBridgeScriptBody" not in renderer_source
    assert "BuildWebInteractionScriptBody" not in renderer_source
    assert "BuildWebUIBootstrapScriptValues" not in renderer_source
    assert "RunInstaller(record.context, resource, parameters" in renderer_source
    assert "var existingInteraction = window.__nexusWebUIInteraction;" not in renderer_source


def _helper_js_error_codes(source: str) -> set[str]:
    discovered: set[str] = set()
    for pattern in _HELPER_JS_ERROR_CODE_PATTERNS:
        discovered.update(pattern.findall(source))
    return discovered


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _first_arg_is_string_literal(node: ast.Call) -> bool:
    if not node.args:
        return False
    first = node.args[0]
    return isinstance(first, ast.Constant) and isinstance(first.value, str)


def _code_keyword_is_string_literal(node: ast.Call) -> bool:
    for keyword in node.keywords:
        if keyword.arg == "code":
            value = keyword.value
            return isinstance(value, ast.Constant) and isinstance(value.value, str)
    return False
