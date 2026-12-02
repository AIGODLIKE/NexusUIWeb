"""Framework Tour business state: task list, progress simulation, and toasts.

Demo-only plumbing owned by ``examples``: it feeds Framework Tour with a
small in-memory task list, a timer-driven progress value, and short toast
events so the page can demonstrate ``plugin.*`` stores, actions declaring
``invalidates``, and the event bridge without touching any real business
system. Nothing here is public framework API.
"""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, cast

from ...i18n import web as _i18n
from ...shared import _blender

TASKS_STATE_KEY = "plugin.tasks"
PROGRESS_STATE_KEY = "plugin.progress"
RESOURCE_PREVIEW_STATE_KEY = "plugin.resource_preview"
TOAST_EVENT_NAME = "plugin.toast"

_TASK_RUN_DELAY_S = 0.6
_TASK_DONE_DELAY_S = 2.4
_PROGRESS_TICK_S = 0.12
_PROGRESS_STEP = 6
_MAX_ACTIVE_TASKS = 12
_MAX_KEPT_TASKS = 30
_ACTIVE_TASK_STATUSES = ("queued", "running")
_I18N_DOMAIN = "framework_tour"

InvalidateCallback = Callable[[str], None]
EmitCallback = Callable[[str, object], None]


class ResourceImageCallback(Protocol):
    def __call__(
        self,
        key: str,
        *,
        mime: str = "application/octet-stream",
        data: bytes | bytearray | memoryview | None = None,
        image: object | None = None,
    ) -> dict[str, object]: ...


@dataclass(slots=True)
class _Progress:
    value: int = 0
    running: bool = False

    def tick(self) -> float | None:
        if not self.running:
            return None
        self.value = min(100, self.value + _PROGRESS_STEP)
        if self.value == 100:
            self.running = False
            if _notify_state_changed(PROGRESS_STATE_KEY):
                _send_toast(_i18n.message(_I18N_DOMAIN, "host.progressCompleted"), "success")
            return None
        if not _notify_state_changed(PROGRESS_STATE_KEY):
            self.running = False
            return None
        return _PROGRESS_TICK_S


_invalidate_state: InvalidateCallback | None = None
_emit_event: EmitCallback | None = None
_resource_image: ResourceImageCallback | None = None

_tasks: list[dict[str, object]] = []
_task_seq = 0
_toast_seq = 0
_progress = _Progress()


def bind_bridge_callbacks(
    invalidate: InvalidateCallback | None,
    emit: EmitCallback | None,
    resource_image: ResourceImageCallback | None = None,
) -> None:
    """Bind the demo bridge callbacks used by timer-driven transitions."""

    global _invalidate_state, _emit_event, _resource_image  # noqa: PLW0603 - demo module wiring.
    _invalidate_state = invalidate
    _emit_event = emit
    _resource_image = resource_image


def snapshot_tasks(query: object, context: object) -> dict[str, object]:
    """State provider for ``plugin.tasks``; the host projects fields."""

    del query, context
    items = []
    for task in _tasks:
        item = dict(task)
        item["title"] = _task_title(task)
        items.append(item)
    return {"items": items}


def snapshot_progress(query: object, context: object) -> dict[str, object]:
    """State provider for ``plugin.progress``."""

    del query, context
    return {
        "item": {
            "id": "demo",
            "label": _i18n.message(_I18N_DOMAIN, "host.progressLabel"),
            "value": _progress.value,
            "running": _progress.running,
        }
    }


def snapshot_resource_preview(query: object, context: object) -> dict[str, object]:
    """State provider for the Framework Tour resourceRef card."""

    del query, context
    resource_image = _resource_image
    if resource_image is None:
        return {
            "item": {
                "id": "resource.preview",
                "label": _i18n.message(_I18N_DOMAIN, "host.resourceNotReady"),
                "resourceRef": None,
                "byteLength": 0,
            }
        }
    image = _active_material_image()
    if image is not None:
        try:
            image_ref = resource_image("resource.preview", image=image)
        except (RuntimeError, TypeError, ValueError):
            pass
        else:
            byte_length = image_ref.get("byteLength")
            return {
                "item": {
                    "id": "resource.preview",
                    "label": _image_label(image),
                    "resourceRef": image_ref,
                    "byteLength": byte_length
                    if isinstance(byte_length, int) and not isinstance(byte_length, bool)
                    else 0,
                }
            }
    data = _fallback_png_bytes()
    ref = resource_image("resource.preview", mime="image/png", data=data)
    byte_length = ref.get("byteLength")
    return {
        "item": {
            "id": "resource.preview",
            "label": _i18n.message(_I18N_DOMAIN, "host.materialPreview"),
            "resourceRef": ref,
            "byteLength": byte_length
            if isinstance(byte_length, int) and not isinstance(byte_length, bool)
            else len(data),
        }
    }


def handle_task_add(payload: object, context: object) -> dict[str, object]:
    """Append one demo task and schedule its queued -> running -> done life."""

    del payload, context
    global _task_seq  # noqa: PLW0603 - demo module counter.
    active = sum(1 for task in _tasks if task["status"] in _ACTIVE_TASK_STATUSES)
    if active >= _MAX_ACTIVE_TASKS:
        return {"added": False, "status": "too_many_tasks"}
    _task_seq += 1
    task_id = f"task_{_task_seq}"
    if not _register_timer(_build_task_timer(task_id), _TASK_RUN_DELAY_S):
        return {"added": False, "scheduled": False, "status": "timer_unavailable"}
    if len(_tasks) >= _MAX_KEPT_TASKS:
        oldest_finished = next(task for task in _tasks if task["status"] not in _ACTIVE_TASK_STATUSES)
        _tasks.remove(oldest_finished)
    _tasks.append(
        {
            "id": task_id,
            "sequence": _task_seq,
            "status": "queued",
            "progress": None,
        }
    )
    return {"added": True, "id": task_id, "scheduled": True}


def handle_task_cancel(payload: object, context: object) -> dict[str, object]:
    """Cancel one queued or running demo task."""

    del context
    data = cast(dict[str, object], payload) if isinstance(payload, dict) else {}
    task_id = data.get("taskId")
    task = _find_task(task_id) if isinstance(task_id, str) else None
    if task is None:
        return {"cancelled": False, "status": "task_not_found"}
    if task["status"] not in _ACTIVE_TASK_STATUSES:
        return {"cancelled": False, "status": "already_finished"}
    task["status"] = "cancelled"
    _send_toast(
        _i18n.message(_I18N_DOMAIN, "host.taskCancelled", title=_task_title(task)),
        "info",
    )
    return {"cancelled": True, "id": task["id"]}


def handle_progress_start(payload: object, context: object) -> dict[str, object]:
    """Restart the demo progress value and tick it to 100 on a timer."""

    del payload, context
    global _progress  # noqa: PLW0603 - each timer owns one progress run.
    if _progress.running:
        return {"started": False, "status": "already_running"}
    _progress = _Progress(running=True)
    if not _register_timer(_progress.tick, _PROGRESS_TICK_S):
        # Without Blender timers finish synchronously so the page still moves.
        _progress.running = False
        _progress.value = 100
        return {"started": True, "status": "completed_immediately"}
    return {"started": True, "status": "running"}


def handle_toast_send(payload: object, context: object) -> dict[str, object]:
    """Emit one short toast event to the page."""

    del payload, context
    global _toast_seq  # noqa: PLW0603 - demo module counter.
    _toast_seq += 1
    sent = _send_toast(
        _i18n.message(_I18N_DOMAIN, "host.toast", count=_toast_seq),
        "info",
    )
    return {"sent": sent, "index": _toast_seq}


def _build_task_timer(task_id: str) -> Callable[[], float | None]:
    def _run() -> float | None:
        task = _find_task(task_id)
        if task is None or task["status"] == "cancelled":
            return None
        if task["status"] == "queued":
            task["status"] = "running"
            _notify_state_changed(TASKS_STATE_KEY)
            return _TASK_DONE_DELAY_S
        if task["status"] == "running":
            task["status"] = "done"
            if _notify_state_changed(TASKS_STATE_KEY):
                _send_toast(
                    _i18n.message(_I18N_DOMAIN, "host.taskCompleted", title=_task_title(task)),
                    "success",
                )
        return None

    return _run


def reset_tasks_and_progress() -> None:
    """Retire this session's timers while keeping finished task history."""

    _progress.running = False
    _progress.value = 0
    for task in _tasks:
        if task["status"] in _ACTIVE_TASK_STATUSES:
            task["status"] = "cancelled"


def _find_task(task_id: str) -> dict[str, object] | None:
    for task in _tasks:
        if task["id"] == task_id:
            return task
    return None


def _task_title(task: dict[str, object]) -> str:
    return _i18n.message(_I18N_DOMAIN, "host.taskTitle", count=task["sequence"])


def _notify_state_changed(key: str) -> bool:
    """Invalidate one state key; report whether the demo client was notified."""

    callback = _invalidate_state
    if callback is None:
        return False
    try:
        callback(key)
    except RuntimeError:
        # The demo client was unregistered while a timer was still alive.
        return False
    return True


def _send_toast(message: str, kind: str) -> bool:
    emit = _emit_event
    if emit is None:
        return False
    try:
        emit(TOAST_EVENT_NAME, {"message": message, "kind": kind})
    except RuntimeError:
        return False
    return True


def _register_timer(callback: Callable[[], float | None], first_interval: float) -> bool:
    bpy = _blender.load_bpy_module()
    if bpy is None:
        return False
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    register = getattr(timers, "register", None)
    if not callable(register):
        return False
    try:
        register(callback, first_interval=first_interval)
    except (ReferenceError, RuntimeError, TypeError, ValueError):
        return False
    return True


def _active_material_image() -> object | None:
    bpy = _blender.load_bpy_module()
    context = getattr(bpy, "context", None) if bpy is not None else None
    active_object = getattr(context, "object", None) or getattr(context, "active_object", None)
    material = getattr(active_object, "active_material", None)
    node_tree = getattr(material, "node_tree", None)
    nodes = getattr(node_tree, "nodes", ()) if node_tree is not None else ()
    for node in nodes:
        image = cast(object | None, getattr(node, "image", None))
        if image is not None:
            return image
    images = getattr(getattr(bpy, "data", None), "images", ()) if bpy is not None else ()
    for image in images:
        return cast(object, image)
    return None


def _image_label(image: object) -> str:
    return str(getattr(image, "name", "") or _i18n.message(_I18N_DOMAIN, "host.materialPreview"))


def _fallback_png_bytes() -> bytes:
    def chunk(kind: bytes, payload: bytes) -> bytes:
        checksum = zlib.crc32(kind + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", checksum)

    width = 2
    height = 1
    rows = b"\x00\xff\x8b\x3d\xff\x00\x00\x00\x00"
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


__all__ = [
    "PROGRESS_STATE_KEY",
    "RESOURCE_PREVIEW_STATE_KEY",
    "TASKS_STATE_KEY",
    "TOAST_EVENT_NAME",
    "bind_bridge_callbacks",
    "handle_progress_start",
    "handle_task_add",
    "handle_task_cancel",
    "handle_toast_send",
    "reset_tasks_and_progress",
    "snapshot_progress",
    "snapshot_resource_preview",
    "snapshot_tasks",
]
