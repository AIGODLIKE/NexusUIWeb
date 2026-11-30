"""Process-exit shutdown hooks for the Nexus UI Web development panel."""

from __future__ import annotations

import atexit
from collections.abc import Callable
from typing import cast

from ..demos import _bridge as _demo_bridge
from ..demos.nexus_agent import service as _nexus_agent_service
from ..demos.voxel_world import bridge as _voxel_bridge
from ..maintenance.status import _performance, _refresh
from ..shared import _blender

_exit_pre_handler: Callable[..., None] | None = None
_load_pre_handler: Callable[..., None] | None = None
_atexit_registered = False
_shutdown_started = False


def install_shutdown_hooks(bpy: object) -> None:
    """Install Blender and Python exit hooks without importing ``web``."""

    global _shutdown_started  # noqa: PLW0603 - re-enable should arm teardown again.
    _shutdown_started = False
    try:
        _install_exit_pre_handler(bpy)
        _install_load_pre_handler(bpy)
        _voxel_bridge.set_save_hooks(bpy, enabled=True)
        _install_atexit_handler()
    except (RuntimeError, TypeError, ValueError) as install_error:
        cleanup_errors = _cleanup_shutdown_hooks(bpy)
        for cleanup_error in cleanup_errors:
            install_error.add_note(f"Shutdown hook rollback failed: {cleanup_error}")
        if isinstance(install_error, RuntimeError):
            raise
        raise RuntimeError("Development shutdown hook registration failed.") from install_error


def uninstall_shutdown_hooks(bpy: object | None) -> None:
    """Remove shutdown hooks registered by this module."""

    cleanup_errors = _cleanup_shutdown_hooks(bpy)
    if cleanup_errors:
        for cleanup_error in cleanup_errors[1:]:
            cleanup_errors[0].add_note(f"Additional shutdown hook cleanup failed: {cleanup_error}")
        raise cleanup_errors[0]


def _cleanup_shutdown_hooks(bpy: object | None) -> tuple[RuntimeError, ...]:
    errors: list[RuntimeError] = []
    try:
        if bpy is not None:
            _voxel_bridge.set_save_hooks(bpy, enabled=False)
    except RuntimeError as exc:
        errors.append(exc)
    try:
        _uninstall_load_pre_handler(bpy)
    except RuntimeError as exc:
        errors.append(exc)
    try:
        _uninstall_exit_pre_handler(bpy)
    except RuntimeError as exc:
        errors.append(exc)
    try:
        _uninstall_atexit_handler()
    except RuntimeError as exc:
        errors.append(exc)
    return tuple(errors)


def shutdown_web_runtime(*, remove_refresh_timer: bool = True) -> None:
    """Release only development-panel resources owned by this package copy."""

    global _shutdown_started  # noqa: PLW0603 - process-local teardown guard.
    if _shutdown_started:
        return
    _nexus_agent_service.shutdown()
    _demo_bridge.unregister_demo_webui_client()
    bpy = _blender.load_bpy_module()
    if bpy is not None and remove_refresh_timer:
        _refresh.remove_visible_refresh_timer(bpy)
    _performance.reset_draw()
    _shutdown_started = True


def _install_exit_pre_handler(bpy: object) -> None:
    global _exit_pre_handler  # noqa: PLW0603 - Blender handler identity must be retained.
    if _exit_pre_handler is not None:
        return
    handlers = getattr(getattr(bpy, "app", None), "handlers", None)
    exit_pre = getattr(handlers, "exit_pre", None)
    append_handler = getattr(exit_pre, "append", None)
    if not callable(append_handler):
        return

    def _on_exit_pre(*_args: object) -> None:
        shutdown_web_runtime()

    persistent = getattr(handlers, "persistent", None)
    handler = cast(Callable[..., None], persistent(_on_exit_pre)) if callable(persistent) else _on_exit_pre
    _exit_pre_handler = handler
    append_handler(handler)


def _uninstall_exit_pre_handler(bpy: object | None) -> None:
    global _exit_pre_handler  # noqa: PLW0603 - Blender handler identity must be retained.
    handler = _exit_pre_handler
    if handler is None:
        return
    if bpy is None:
        raise RuntimeError("Blender is unavailable while the development exit hook remains installed.")
    handlers = getattr(getattr(bpy, "app", None), "handlers", None)
    exit_pre = getattr(handlers, "exit_pre", None)
    remove_handler = getattr(exit_pre, "remove", None)
    if not callable(remove_handler):
        raise RuntimeError("Blender exit handler removal is unavailable.")
    try:
        remove_handler(handler)
    except ValueError:
        pass
    _exit_pre_handler = None


def _install_load_pre_handler(bpy: object) -> None:
    global _load_pre_handler  # noqa: PLW0603 - Blender handler identity must be retained.
    if _load_pre_handler is not None:
        return
    handlers = getattr(getattr(bpy, "app", None), "handlers", None)
    load_pre = getattr(handlers, "load_pre", None)
    append_handler = getattr(load_pre, "append", None)
    if not callable(append_handler):
        return

    def _on_load_pre(*_args: object) -> None:
        _demo_bridge.abandon_demo_for_file_load()
        try:
            _demo_bridge.unregister_demo_window_clients()
        except (ReferenceError, RuntimeError):
            pass
        _nexus_agent_service.shutdown()

    persistent = getattr(handlers, "persistent", None)
    handler = cast(Callable[..., None], persistent(_on_load_pre)) if callable(persistent) else _on_load_pre
    _load_pre_handler = handler
    append_handler(handler)


def _uninstall_load_pre_handler(bpy: object | None) -> None:
    global _load_pre_handler  # noqa: PLW0603 - Blender handler identity must be retained.
    handler = _load_pre_handler
    if handler is None:
        return
    if bpy is None:
        raise RuntimeError("Blender is unavailable while the development load hook remains installed.")
    handlers = getattr(getattr(bpy, "app", None), "handlers", None)
    load_pre = getattr(handlers, "load_pre", None)
    remove_handler = getattr(load_pre, "remove", None)
    if not callable(remove_handler):
        raise RuntimeError("Blender load handler removal is unavailable.")
    try:
        remove_handler(handler)
    except ValueError:
        pass
    _load_pre_handler = None


def _install_atexit_handler() -> None:
    global _atexit_registered  # noqa: PLW0603 - atexit registration is process-local.
    if _atexit_registered:
        return
    _atexit_registered = True
    atexit.register(_on_python_exit)


def _uninstall_atexit_handler() -> None:
    global _atexit_registered  # noqa: PLW0603 - atexit registration is process-local.
    if not _atexit_registered:
        return
    atexit.unregister(_on_python_exit)
    _atexit_registered = False


def _on_python_exit() -> None:
    shutdown_web_runtime()


__all__ = [
    "install_shutdown_hooks",
    "shutdown_web_runtime",
    "uninstall_shutdown_hooks",
]
