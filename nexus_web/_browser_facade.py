"""Provider dispatch for plugin-owned browser controls."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from ._public_conversion import raise_web_operation_error, web_window_state_from_session
from .contracts.browser import WebBrowserOperation, WebBrowserOperationKind
from .contracts.session import WebSessionInfo
from .public import WebWindowState

if TYPE_CHECKING:
    from .app import WebPlugin


def browser_state(plugin: WebPlugin, window_key: str, kind: WebBrowserOperationKind, url: str | None) -> WebWindowState:
    try:
        provider = plugin._provider_for_operation(operation=f"control Web window '{window_key}'")
        result = provider.call(
            "browser_client_operation",
            {
                "client_key": plugin.client_key,
                "operation": WebBrowserOperation(plugin_id=plugin.plugin_id, window_key=window_key, kind=kind, url=url),
            },
        )
        return web_window_state_from_session(cast(WebSessionInfo, result))
    except RuntimeError as exc:
        raise_web_operation_error(exc)
