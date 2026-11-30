"""Action bridge owned by Interaction Lab."""

from __future__ import annotations

from ...shared._web_protocols import DemoWebUIBridgeLike
from .. import _bridge_support
from .logic import actions

_PING_ACTION = "plugin.demo.ping"
_COMMAND_ACTION = "plugin.demo.command"


def configure(bridge: DemoWebUIBridgeLike) -> None:
    bridge.action(_PING_ACTION, _handle_ping)
    bridge.action(_COMMAND_ACTION, _handle_command)


def _handle_ping(payload: object, context: object) -> object:
    del context
    data = _bridge_support.payload_object(payload)
    return {
        "kind": "pong",
        "count": _bridge_support.next_action_count(),
        "eventIndex": _bridge_support.payload_int(data, "eventIndex"),
    }


def _handle_command(payload: object, context: object) -> object:
    del context
    data = _bridge_support.payload_object(payload)
    command = _bridge_support.payload_string(data, "command", fallback="unknown")
    label = _bridge_support.payload_string(data, "label", fallback=command)
    creation = actions.schedule_command(command=command, label=label)
    return {
        "kind": "command_ack",
        "count": _bridge_support.next_action_count(),
        "command": command,
        "label": label,
        **creation,
    }


__all__ = ["configure"]
