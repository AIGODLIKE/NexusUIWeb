"""Action and lifecycle bridge owned by the Voxel World demo."""

from __future__ import annotations

from collections.abc import Callable

from ...shared import _blender, _surface_adapter
from ...shared._web_protocols import DemoWebUIBridgeLike
from .. import _bridge_support
from .._catalog import _PANEL_PLUGIN_ID
from .logic import actions, roam

_GENERATE_ACTION = "plugin.voxel_world.generate"
_ROAM_ENTER_ACTION = "plugin.voxel_world.roam_enter"
_WINDOW_KEY = "voxel_world"
_CLOSE_WATCH_INTERVAL_SECONDS = 1.0

_dispose_client: Callable[[], bool] | None = None
_close_watch_running = False


def configure(bridge: DemoWebUIBridgeLike) -> None:
    def generate(payload: object, context: object) -> object:
        def notify(status: str) -> None:
            try:
                bridge.event.emit("plugin.voxel_world.generation", {"status": status})
            except (ReferenceError, RuntimeError):
                pass  # The demo window may already be closed.

        return {
            "kind": "voxel_world_generate_ack",
            "count": _bridge_support.next_action_count(),
            **actions.schedule_generate(_bridge_support.payload_object(payload), notify),
        }

    bridge.action(_GENERATE_ACTION, generate)
    bridge.action(_ROAM_ENTER_ACTION, _handle_roam_enter)
    roam.bind_walk_emit(bridge.event.emit)


def on_opened(dispose_client: Callable[[], bool]) -> None:
    global _dispose_client  # noqa: PLW0603 - callback belongs to one demo client.
    _dispose_client = dispose_client
    _ensure_close_watch_timer()


def unbind() -> None:
    global _dispose_client  # noqa: PLW0603 - release the owning demo client.
    actions.cancel_generation()
    roam.request_exit(restore_scene=True)
    roam.bind_walk_emit(None)
    _dispose_client = None
    if not _close_watch_running:
        _remove_close_watch_timer()


def abandon_for_file_load() -> None:
    roam.abandon_for_file_load()
    actions.abandon_for_file_load()


def _before_save(_filepath: object) -> None:
    # An unlinked build can contain referenced meshes and materials. Discard it
    # before Blender serializes data-blocks; the completed terrain stays intact.
    roam.pause_for_save()
    actions.scene_preview.pause()
    actions.cancel_generation("cancelled_for_save")


def _after_save(_filepath: object) -> None:
    actions.scene_preview.resume()
    roam.resume_after_save()


def set_save_hooks(bpy: object, *, enabled: bool) -> None:
    handlers = bpy.app.handlers
    for name, callback in (("save_pre", _before_save), ("save_post", _after_save), ("save_post_fail", _after_save)):
        callbacks = getattr(handlers, name, None)
        if callbacks is None:
            if enabled:
                raise RuntimeError(f"Blender save handler {name} is unavailable.")
            continue
        if enabled and callback not in callbacks:
            callbacks.append(handlers.persistent(callback))
        elif not enabled and callback in callbacks:
            callbacks.remove(callback)


def _handle_roam_enter(payload: object, context: object) -> object:
    del payload, context
    entering = roam.schedule_enter()
    return {
        "kind": "voxel_world_roam_enter_ack",
        "count": _bridge_support.next_action_count(),
        **entering,
    }


def _close_watch_tick() -> float | None:
    global _close_watch_running  # noqa: PLW0603 - guards timer self-removal.
    dispose_client = _dispose_client
    if dispose_client is None:
        return None
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return _CLOSE_WATCH_INTERVAL_SECONDS
    try:
        window_open = runtime_adapter.window_exists(plugin_id=_PANEL_PLUGIN_ID, window_key=_WINDOW_KEY)
    except (ReferenceError, RuntimeError):
        return _CLOSE_WATCH_INTERVAL_SECONDS
    if window_open:
        return _CLOSE_WATCH_INTERVAL_SECONDS
    _close_watch_running = True
    try:
        dispose_client()
    except RuntimeError:
        return _CLOSE_WATCH_INTERVAL_SECONDS
    finally:
        _close_watch_running = False
    return None


def _blender_timers() -> object | None:
    bpy = _blender.load_bpy_module()
    if bpy is None:
        return None
    return getattr(getattr(bpy, "app", None), "timers", None)


def _ensure_close_watch_timer() -> None:
    timers = _blender_timers()
    register = getattr(timers, "register", None)
    if not callable(register):
        return
    is_registered = getattr(timers, "is_registered", None)
    if callable(is_registered) and is_registered(_close_watch_tick):
        return
    register(_close_watch_tick, first_interval=_CLOSE_WATCH_INTERVAL_SECONDS)


def _remove_close_watch_timer() -> None:
    timers = _blender_timers()
    is_registered = getattr(timers, "is_registered", None)
    unregister = getattr(timers, "unregister", None)
    if not callable(is_registered) or not callable(unregister):
        return
    if not is_registered(_close_watch_tick):
        return
    try:
        unregister(_close_watch_tick)
    except ValueError:
        pass


__all__ = ["abandon_for_file_load", "configure", "on_opened", "set_save_hooks", "unbind"]
