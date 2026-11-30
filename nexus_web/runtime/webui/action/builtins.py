"""Host-owned WebUI action registry for trusted builtin actions."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeGuard, cast

from ....contracts.client_context import client_scope_key
from ....contracts.errors import ignore_exception
from ....contracts.json import JSONValue
from ....identity.resolution import shared_namespace
from ....sharing import get_or_create_owned_state
from ..budget import release_request, reserve_request, webui_request_budget_store
from ..protocol import WebUIActionRequest, WebUIResponse, error_response, success_response
from ..protocol_base import WebUIErrorCode, WebUIProtocolError, new_debug_id, validate_json_value
from ..state.guard import ValidatedStateGuard

_WEBUI_BUILTIN_ACTION_NAMESPACE = shared_namespace("webui")
_WEBUI_BUILTIN_ACTION_REGISTRY_NAME = "builtin_action_registry"
_BUILTIN_ACTION_NAME_RE = re.compile(r"^blender\.[a-z0-9_]+(?:\.[a-z0-9_]+)*$")
_BUILTIN_ACTION_EXCEPTIONS: tuple[type[Exception], ...] = (Exception,)

StateGuardValidator = Callable[[JSONValue, tuple[str, ...]], ValidatedStateGuard]
BuiltinActionHandler = Callable[[JSONValue, "BuiltinActionContext"], JSONValue]


@dataclass(frozen=True, slots=True)
class BuiltinActionContext:
    """Trusted context passed to one host-owned WebUI action."""

    plugin_id: str
    client_key: str
    session_id: str
    document_id: str
    surface_id: str | None
    window_key: str | None
    origin: str
    state_guard: ValidatedStateGuard


@dataclass(frozen=True, slots=True)
class BuiltinActionDispatchResult:
    response: WebUIResponse
    invalidates: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RegisteredBuiltinAction:
    name: str
    handler: BuiltinActionHandler
    invalidates: tuple[str, ...]
    allowed_state_keys: tuple[str, ...]


def register_builtin_webui_action(
    *,
    name: str,
    handler: BuiltinActionHandler,
    invalidates: tuple[str, ...],
    allowed_state_keys: tuple[str, ...],
    replace_existing: bool = False,
) -> RegisteredBuiltinAction:
    """Register one host-owned builtin WebUI action."""

    action_name = _validate_builtin_action_name(name)
    invalidated_state_keys = _normalize_nonempty_tokens(invalidates, label="invalidation")
    guard_state_keys = _normalize_nonempty_tokens(allowed_state_keys, label="state guard")
    actions = _builtin_actions()
    if action_name in actions and not replace_existing:
        raise WebUIProtocolError(
            WebUIErrorCode.DUPLICATE_REGISTRATION,
            f"WebUI builtin action is already registered: {action_name}.",
        )
    action = RegisteredBuiltinAction(
        name=action_name,
        handler=handler,
        invalidates=invalidated_state_keys,
        allowed_state_keys=guard_state_keys,
    )
    actions[action_name] = action
    return action


def discard_builtin_webui_actions() -> None:
    """Discard every host-owned builtin WebUI action."""

    _store()["builtin_actions"] = {}


def dispatch_builtin_webui_action(
    *,
    plugin_id: str,
    client_key: str,
    session_id: str,
    document_id: str,
    surface_id: str | None,
    window_key: str | None,
    origin: str,
    request: WebUIActionRequest,
    validate_state_guard: StateGuardValidator,
) -> BuiltinActionDispatchResult | None:
    """Dispatch a builtin action, or return ``None`` when the name is not builtin."""

    action = _builtin_actions().get(request.name)
    if not _is_registered_builtin_action(action):
        return None
    scope_key = client_scope_key(plugin_id, client_key)
    budget_error = reserve_request(
        webui_request_budget_store(),
        scope_key=scope_key,
        session_id=session_id,
        document_id=document_id,
    )
    if budget_error is not None:
        return BuiltinActionDispatchResult(
            error_response(
                request_id=request.request_id,
                session_id=session_id,
                document_id=document_id,
                channel="action",
                method="action.call",
                code=budget_error,
                message="WebUI request budget exceeded.",
            )
        )
    try:
        return _dispatch_reserved_builtin_action(
            action=action,
            plugin_id=plugin_id,
            client_key=client_key,
            session_id=session_id,
            document_id=document_id,
            surface_id=surface_id,
            window_key=window_key,
            origin=origin,
            request=request,
            validate_state_guard=validate_state_guard,
        )
    finally:
        release_request(
            webui_request_budget_store(),
            scope_key=scope_key,
            session_id=session_id,
            document_id=document_id,
        )


def _dispatch_reserved_builtin_action(
    *,
    action: RegisteredBuiltinAction,
    plugin_id: str,
    client_key: str,
    session_id: str,
    document_id: str,
    surface_id: str | None,
    window_key: str | None,
    origin: str,
    request: WebUIActionRequest,
    validate_state_guard: StateGuardValidator,
) -> BuiltinActionDispatchResult:
    try:
        state_guard = validate_state_guard(request.payload, action.allowed_state_keys)
        result = action.handler(
            validate_json_value(request.payload),
            BuiltinActionContext(
                plugin_id=plugin_id,
                client_key=client_key,
                session_id=session_id,
                document_id=document_id,
                surface_id=surface_id,
                window_key=window_key,
                origin=origin,
                state_guard=state_guard,
            ),
        )
        return BuiltinActionDispatchResult(
            success_response(
                request_id=request.request_id,
                session_id=session_id,
                document_id=document_id,
                channel="action",
                method="action.call",
                result=result,
            ),
            invalidates=action.invalidates,
        )
    except WebUIProtocolError as exc:
        return BuiltinActionDispatchResult(
            error_response(
                request_id=request.request_id,
                session_id=session_id,
                document_id=document_id,
                channel="action",
                method="action.call",
                code=exc.code,
                message=exc.message,
            )
        )
    except _BUILTIN_ACTION_EXCEPTIONS as exc:
        return _handler_failed_response(
            request=request,
            session_id=session_id,
            document_id=document_id,
            exc=exc,
        )


def _handler_failed_response(
    *,
    request: WebUIActionRequest,
    session_id: str,
    document_id: str,
    exc: BaseException,
) -> BuiltinActionDispatchResult:
    debug_id = new_debug_id()
    ignore_exception(
        "WebUIBridge",
        exc,
        f"builtin action handler failed ({debug_id})",
        throttle_key=f"WebUIBridge:builtin_action:{request.name}",
    )
    return BuiltinActionDispatchResult(
        error_response(
            request_id=request.request_id,
            session_id=session_id,
            document_id=document_id,
            channel="action",
            method="action.call",
            code=WebUIErrorCode.HANDLER_FAILED,
            message="WebUI builtin action handler failed.",
            debug_id=debug_id,
        )
    )


def _validate_builtin_action_name(name: str) -> str:
    value = str(name).strip()
    if not _BUILTIN_ACTION_NAME_RE.fullmatch(value):
        raise WebUIProtocolError(WebUIErrorCode.INVALID_PARAMS, "WebUI builtin action name is invalid.")
    return value


def _normalize_nonempty_tokens(values: tuple[str, ...], *, label: str) -> tuple[str, ...]:
    normalized: list[str] = []
    for raw_value in values:
        value = str(raw_value).strip()
        if not value:
            raise WebUIProtocolError(WebUIErrorCode.INVALID_PARAMS, f"WebUI builtin action {label} is invalid.")
        normalized.append(value)
    return tuple(dict.fromkeys(normalized))


def _store() -> dict[str, object]:
    raw = get_or_create_owned_state(
        namespace=_WEBUI_BUILTIN_ACTION_NAMESPACE,
        name=_WEBUI_BUILTIN_ACTION_REGISTRY_NAME,
        state_kind="runtime.webui.builtin_actions",
        state_abi=1,
        factory=_new_store,
    )
    if isinstance(raw, dict):
        return cast(dict[str, object], raw)
    raise RuntimeError("WebUI builtin action registry shared slot is not a dict.")


def _new_store() -> object:
    return {"builtin_actions": {}}


def _builtin_actions() -> dict[str, RegisteredBuiltinAction]:
    actions = _store().setdefault("builtin_actions", {})
    if isinstance(actions, dict):
        return cast(dict[str, RegisteredBuiltinAction], actions)
    raise RuntimeError("WebUI builtin action registry entry is not a dict.")


def _is_registered_builtin_action(value: object) -> TypeGuard[RegisteredBuiltinAction]:
    return isinstance(value, RegisteredBuiltinAction)


__all__ = [
    "BuiltinActionContext",
    "BuiltinActionDispatchResult",
    "BuiltinActionHandler",
    "RegisteredBuiltinAction",
    "StateGuardValidator",
    "discard_builtin_webui_actions",
    "dispatch_builtin_webui_action",
    "register_builtin_webui_action",
]
