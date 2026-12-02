"""Trusted WebUI state for the Nexus Agent local bridge session."""

from __future__ import annotations

from ...shared._web_protocols import DemoWebUIBridgeLike
from . import service

_SESSION_STATE_KEY = "plugin.nexus_agent.session"
_PREPARE_ACTION = "plugin.nexus_agent.prepare"
_STATUS_ACTION = "plugin.nexus_agent.status"


def configure(bridge: DemoWebUIBridgeLike) -> None:
    def snapshot(query: object, context: object) -> dict[str, object]:
        del query, context
        return {
            "item": {
                **service.startup_snapshot(),
                "token": service.current_session_token() or "",
            }
        }

    def prepare(payload: object, context: object) -> dict[str, object]:
        del payload, context
        return service.request_environment_prepare()

    def status(payload: object, context: object) -> dict[str, object]:
        del context
        retry = isinstance(payload, dict) and payload.get("retryConnection") is True
        return {**service.startup_snapshot(retry_connection=retry), "token": service.current_session_token() or ""}

    bridge.state(
        _SESSION_STATE_KEY,
        snapshot,
        shape="item",
        fields={
            "phase": {"type": "string"},
            "messageKey": {"type": "string"},
            "targetVersion": {"type": "string"},
            "preparationErrorKey": {"type": "string"},
            "token": {"type": "string", "sensitivity": "user_content"},
        },
        default_fields=("phase", "messageKey", "targetVersion", "preparationErrorKey", "token"),
        sensitivity="user_content",
    )
    bridge.action(_PREPARE_ACTION, prepare, invalidates=(_SESSION_STATE_KEY,))
    bridge.action(_STATUS_ACTION, status, invalidates=(_SESSION_STATE_KEY,))


__all__ = ["configure"]
