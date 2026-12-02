"""State, action, and event bridge owned by Framework Tour."""

from __future__ import annotations

from ...shared._web_protocols import DemoWebUIBridgeLike
from . import logic
from .logic import reset_tasks_and_progress

_TASK_ADD_ACTION = "plugin.demo.task.add"
_TASK_CANCEL_ACTION = "plugin.demo.task.cancel"
_PROGRESS_START_ACTION = "plugin.demo.progress.start"
_TOAST_SEND_ACTION = "plugin.demo.toast.send"


def configure(bridge: DemoWebUIBridgeLike) -> None:
    bridge.state(
        logic.TASKS_STATE_KEY,
        logic.snapshot_tasks,
        shape="list",
        fields={
            "id": {"type": "string"},
            "title": {"type": "string"},
            "status": {"type": "string", "enum": ("queued", "running", "done", "cancelled")},
            "progress": {"type": "number", "nullable": True},
        },
        default_fields=("id", "title", "status", "progress"),
    )
    bridge.state(
        logic.PROGRESS_STATE_KEY,
        logic.snapshot_progress,
        shape="item",
        fields={
            "id": {"type": "string"},
            "label": {"type": "string"},
            "value": {"type": "number"},
            "running": {"type": "boolean"},
        },
        default_fields=("id", "label", "value", "running"),
    )
    bridge.state(
        logic.RESOURCE_PREVIEW_STATE_KEY,
        logic.snapshot_resource_preview,
        shape="item",
        fields={
            "id": {"type": "string"},
            "label": {"type": "string"},
            "resourceRef": {"type": "object", "nullable": True},
            "byteLength": {"type": "number"},
        },
        default_fields=("id", "label", "resourceRef", "byteLength"),
    )
    bridge.action(_TASK_ADD_ACTION, logic.handle_task_add, invalidates=(logic.TASKS_STATE_KEY,))
    bridge.action(_TASK_CANCEL_ACTION, logic.handle_task_cancel, invalidates=(logic.TASKS_STATE_KEY,))
    bridge.action(_PROGRESS_START_ACTION, logic.handle_progress_start, invalidates=(logic.PROGRESS_STATE_KEY,))
    bridge.action(_TOAST_SEND_ACTION, logic.handle_toast_send)
    logic.bind_bridge_callbacks(bridge.state.invalidate, bridge.event.emit, bridge.resource.image)


def unbind() -> None:
    logic.bind_bridge_callbacks(None, None, None)


__all__ = ["configure", "reset_tasks_and_progress", "unbind"]
