"""Host injection point for builtin WebUI state providers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from ..backend.webui.actions import (
    BlenderWebUIActionContext,
    BlenderWebUIActionSpec,
    blender_webui_action_specs,
)
from ..backend.webui.interaction_transform import (
    BlenderInteractionTransformBackend,
    register_interaction_transform_undo_operator,
    unregister_interaction_transform_undo_operator,
)
from ..backend.webui.state.context import (
    BlenderStateContextHint,
    BlenderStatePollTarget,
    bind_blender_state_context_hint,
    snapshot_blender_state_context_for_area,
)
from ..backend.webui.state.providers import (
    BLENDER_STATE_KEYS,
    BlenderWebUIStateError,
    BlenderWebUIStateProviderSpec,
    blender_webui_state_provider_specs,
    install_blender_webui_state_watchers,
    uninstall_blender_webui_state_watchers,
)
from ..contracts.errors import report_exception
from ..contracts.json import JSONValue
from ..public import WebStateContext, WebStateHandler, WebStateQuery
from ..runtime.webui.action.builtins import (
    BuiltinActionContext,
    BuiltinActionHandler,
    discard_builtin_webui_actions,
    register_builtin_webui_action,
)
from ..runtime.webui.interaction.transform_backend import (
    discard_interaction_transform_backend,
    register_interaction_transform_backend,
)
from ..runtime.webui.interaction.transform_controller import (
    cancel_all_interaction_transform_transactions,
)
from ..runtime.webui.protocol_base import WebUIErrorCode, WebUIProtocolError
from ..runtime.webui.state.provider_context import StateProviderContext, current_state_provider_context
from ..runtime.webui.state.registry import (
    BuiltinStateQuerySchema,
    StateProviderSchema,
    discard_builtin_state_providers,
    register_builtin_state_provider,
)
from ..runtime.webui.state.scheduler_registry import (
    builtin_state_subscription_targets,
    has_builtin_state_subscriptions,
    invalidate_builtin_state_subscriptions,
)
from ..runtime.webui.state.types import BuiltinStateSubscriptionTarget
from .window.registry import WebWindowRecord, get_web_window_registry

_installed = False
_install_pending = False
_BLENDER_ERROR_CODES: Final[frozenset[str]] = frozenset(code.value for code in WebUIErrorCode)


def install_web_host_builtin_state_providers() -> None:
    """Register host-owned builtin state providers and Blender dirty hooks."""

    global _installed
    global _install_pending

    if _installed:
        return
    if _install_pending:
        uninstall_web_host_builtin_state_providers()
    _install_pending = True
    try:
        for spec in blender_webui_state_provider_specs():
            register_builtin_state_provider(
                key=spec.key,
                handler=_wrap_blender_state_handler(spec),
                schema=StateProviderSchema(
                    shape=spec.shape,
                    fields=spec.fields,
                    default_fields=spec.default_fields,
                    filterable=spec.filterable,
                    sortable=spec.sortable,
                    default_limit=spec.default_limit,
                    max_limit=spec.max_limit,
                    permissions=spec.permissions,
                    sensitivity=spec.sensitivity,
                ),
                query=BuiltinStateQuerySchema(
                    query_keys=spec.query_keys,
                    required_query_any=spec.required_query_any,
                    max_query_list_lengths=spec.max_query_list_lengths,
                ),
                replace_existing=True,
            )
        for action in blender_webui_action_specs():
            register_builtin_webui_action(
                name=action.name,
                handler=_wrap_blender_action_handler(action),
                invalidates=action.invalidates,
                allowed_state_keys=action.allowed_state_keys,
                replace_existing=True,
            )
        register_interaction_transform_backend(BlenderInteractionTransformBackend())
        if not register_interaction_transform_undo_operator():
            raise RuntimeError("Blender interaction undo operator failed to install.")
        watchers_installed = install_blender_webui_state_watchers(
            _mark_blender_states_dirty,
            poll_targets=_blender_state_subscription_targets,
            should_poll=_has_blender_state_subscriptions,
        )
        if not watchers_installed:
            raise RuntimeError("Blender builtin state watchers failed to install.")
    except RuntimeError:
        cleanup_errors = _cleanup_builtin_state_providers()
        for index, cleanup_error in enumerate(cleanup_errors):
            report_exception(
                "WebHostBuiltinState",
                cleanup_error,
                "Builtin state installation rollback remains incomplete.",
                throttle_key=f"WebHostBuiltinState:install_rollback:{index}",
            )
        if not cleanup_errors:
            _install_pending = False
        raise
    _installed = True
    _install_pending = False


def uninstall_web_host_builtin_state_providers() -> None:
    """Remove Blender dirty hooks for builtin state providers."""

    global _installed
    global _install_pending

    cleanup_errors = _cleanup_builtin_state_providers()
    if cleanup_errors:
        _install_pending = True
        for index, cleanup_error in enumerate(cleanup_errors[1:], start=1):
            report_exception(
                "WebHostBuiltinState",
                cleanup_error,
                "Additional builtin state cleanup failed.",
                throttle_key=f"WebHostBuiltinState:uninstall:{index}",
            )
        raise cleanup_errors[0]
    _installed = False
    _install_pending = False


def web_host_builtin_state_cleanup_pending() -> bool:
    """Return whether the builtin-state stage owns installed or residual state."""

    return _installed or _install_pending


def _cleanup_builtin_state_providers() -> tuple[RuntimeError, ...]:
    actions: tuple[Callable[[], object], ...] = (
        lambda: cancel_all_interaction_transform_transactions(flush=True),
        uninstall_blender_webui_state_watchers,
        unregister_interaction_transform_undo_operator,
        discard_interaction_transform_backend,
        discard_builtin_webui_actions,
        discard_builtin_state_providers,
    )
    errors: list[RuntimeError] = []
    for action in actions:
        try:
            action()
        except RuntimeError as exc:
            errors.append(exc)
    return tuple(errors)


def _wrap_blender_state_handler(spec: BlenderWebUIStateProviderSpec) -> WebStateHandler:
    def _handler(query: WebStateQuery, context: WebStateContext) -> JSONValue:
        try:
            hint = _blender_context_hint_for_provider(current_state_provider_context())
            with bind_blender_state_context_hint(hint):
                return spec.handler(query, context)
        except BlenderWebUIStateError as exc:
            raise WebUIProtocolError(_webui_error_code(exc.code), exc.message) from exc

    return _handler


def _wrap_blender_action_handler(spec: BlenderWebUIActionSpec) -> BuiltinActionHandler:
    def _handler(payload: JSONValue, context: BuiltinActionContext) -> JSONValue:
        try:
            hint = _blender_context_hint_for_builtin_action(context)
            action_context = BlenderWebUIActionContext(
                state_key=context.state_guard.state_key,
                canonical_key=context.state_guard.canonical_key,
                query=context.state_guard.query,
                member_ids=context.state_guard.member_ids,
            )
            with bind_blender_state_context_hint(hint):
                return spec.handler(payload, action_context)
        except BlenderWebUIStateError as exc:
            raise WebUIProtocolError(_webui_error_code(exc.code), exc.message) from exc

    return _handler


def _webui_error_code(code: str) -> WebUIErrorCode:
    if code in _BLENDER_ERROR_CODES:
        return WebUIErrorCode(code)
    return WebUIErrorCode.PROVIDER_FAILED


def _mark_blender_states_dirty(keys: tuple[str, ...]) -> None:
    for key in keys:
        if key in BLENDER_STATE_KEYS:
            invalidate_builtin_state_subscriptions(key=key)


def _has_blender_state_subscriptions() -> bool:
    return has_builtin_state_subscriptions(keys=BLENDER_STATE_KEYS)


def _blender_state_subscription_targets() -> tuple[BlenderStatePollTarget, ...]:
    return tuple(
        BlenderStatePollTarget(
            state_key=target.state_key,
            canonical_key=target.canonical_key,
            query=target.query,
            fields=target.fields,
            connection_epoch=target.connection_epoch,
            context_hint=_blender_context_hint_for_target(target),
        )
        for target in builtin_state_subscription_targets(keys=BLENDER_STATE_KEYS)
    )


def _blender_context_hint_for_provider(context: StateProviderContext | None) -> BlenderStateContextHint | None:
    if context is None:
        return None
    if context.window_key is None:
        return None
    record = _current_record_for_context(context)
    if record is None:
        return None
    return _blender_context_hint_for_record(record)


def _blender_context_hint_for_builtin_action(context: BuiltinActionContext) -> BlenderStateContextHint | None:
    if context.window_key is None:
        return None
    record = get_web_window_registry().get(plugin_id=context.plugin_id, window_key=context.window_key)
    if record is None:
        return None
    if (
        record.client_key != context.client_key
        or record.session_id != context.session_id
        or record.surface_id != context.surface_id
    ):
        return None
    return _blender_context_hint_for_record(record)


def _blender_context_hint_for_target(target: BuiltinStateSubscriptionTarget) -> BlenderStateContextHint | None:
    if target.window_key is None:
        return None
    record = get_web_window_registry().get(plugin_id=target.plugin_id, window_key=target.window_key)
    if record is None:
        return None
    if (
        record.client_key != target.client_key
        or record.session_id != target.session_id
        or record.surface_id != target.surface_id
    ):
        return None
    return _blender_context_hint_for_record(record)


def _current_record_for_context(context: StateProviderContext) -> WebWindowRecord | None:
    window_key = context.window_key
    if window_key is None:
        return None
    record = get_web_window_registry().get(plugin_id=context.plugin_id, window_key=window_key)
    if record is None:
        return None
    if (
        record.client_key != context.client_key
        or record.session_id != context.session_id
        or record.surface_id != context.surface_id
    ):
        return None
    return record


def _blender_context_hint_for_record(record: WebWindowRecord) -> BlenderStateContextHint | None:
    area_key = record.area_key
    if area_key is None:
        return None
    return snapshot_blender_state_context_for_area(
        window_pointer=area_key.window_pointer,
        area_pointer=area_key.area_pointer,
    )


__all__ = [
    "install_web_host_builtin_state_providers",
    "uninstall_web_host_builtin_state_providers",
]
