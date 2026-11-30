"""Nexus UI Web visible-session refresh hooks."""

from __future__ import annotations

from ...shared import _blender, _surface_adapter
from ...shared._blender_protocols import BpyModuleLike
from ...shared._constants import (
    _ACTIVE_SESSION_STATUSES,
    _PANEL_REFRESH_INTERVAL_SECONDS,
    _VISIBLE_REFRESH_INTERVAL_SECONDS,
)
from ...shared._web_protocols import WebRuntimePanelAdapterLike
from ._session import is_visible_demo_session, session_summary_from_value

_visible_refresh_timer_installed = False
_panel_refresh_timer_installed = False
_panel_registered = False


def set_panel_registered(value: bool) -> None:
    global _panel_registered  # noqa: PLW0603 - panel registration state gates Blender timers.
    _panel_registered = value


def has_active_visible_demo_session(runtime_adapter: WebRuntimePanelAdapterLike) -> bool:
    try:
        summary = session_summary_from_value(runtime_adapter.get_session_summary())
    except RuntimeError:
        return False
    if summary is None:
        return False
    return any(
        session.status in _ACTIVE_SESSION_STATUSES and is_visible_demo_session(session) for session in summary.sessions
    )


def sync_visible_demo_scale(runtime_adapter: WebRuntimePanelAdapterLike, bpy: BpyModuleLike) -> None:
    """Submit the demo multiplier; only the host may calculate and write scale."""

    try:
        summary = session_summary_from_value(runtime_adapter.get_session_summary())
    except RuntimeError:
        return
    if summary is None:
        return
    multiplier = _blender.current_examples_scale_multiplier(bpy)
    for session in summary.sessions:
        if session.status in _ACTIVE_SESSION_STATUSES and is_visible_demo_session(session):
            try:
                runtime_adapter.set_visible_session_scale_multiplier(session.session_id, multiplier)
            except RuntimeError:
                continue


def is_visible_refresh_timer_registered(bpy: BpyModuleLike) -> bool:
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    is_registered = getattr(timers, "is_registered", None)
    return bool(callable(is_registered) and is_registered(visible_refresh_timer_tick))


def visible_refresh_timer_tick() -> float | None:
    global _visible_refresh_timer_installed  # noqa: PLW0603 - Blender timer state is module-local.
    bpy = _blender.load_bpy_module()
    try:
        runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    except ModuleNotFoundError:
        runtime_adapter = None
    if (
        not _panel_registered
        or bpy is None
        or runtime_adapter is None
        or not has_active_visible_demo_session(runtime_adapter)
    ):
        _visible_refresh_timer_installed = False
        return None
    sync_visible_demo_scale(runtime_adapter, bpy)
    _blender.tag_view3d_redraw(bpy)
    return _VISIBLE_REFRESH_INTERVAL_SECONDS


def is_panel_refresh_timer_registered(bpy: BpyModuleLike) -> bool:
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    is_registered = getattr(timers, "is_registered", None)
    return bool(callable(is_registered) and is_registered(panel_refresh_timer_tick))


def panel_refresh_timer_tick() -> float | None:
    global _panel_refresh_timer_installed  # noqa: PLW0603 - Blender timer state is module-local.
    bpy = _blender.load_bpy_module()
    if not _panel_registered or bpy is None:
        _panel_refresh_timer_installed = False
        return None
    from . import _state

    state = _state.get_panel_state()
    _blender.tag_view3d_redraw(bpy)
    if not state.requires_panel_refresh_timer:
        _panel_refresh_timer_installed = False
        return None
    return _PANEL_REFRESH_INTERVAL_SECONDS


def ensure_visible_refresh_timer(bpy: BpyModuleLike) -> None:
    global _visible_refresh_timer_installed  # noqa: PLW0603 - Blender timer state is module-local.
    if _visible_refresh_timer_installed and is_visible_refresh_timer_registered(bpy):
        _blender.tag_view3d_redraw(bpy)
        return
    _visible_refresh_timer_installed = False
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    register_timer = getattr(timers, "register", None)
    if callable(register_timer):
        register_timer(visible_refresh_timer_tick)
        _visible_refresh_timer_installed = True
    _blender.tag_view3d_redraw(bpy)


def ensure_panel_refresh_timer(bpy: BpyModuleLike) -> None:
    global _panel_refresh_timer_installed  # noqa: PLW0603 - Blender timer state is module-local.
    if _panel_refresh_timer_installed and is_panel_refresh_timer_registered(bpy):
        _blender.tag_view3d_redraw(bpy)
        return
    _panel_refresh_timer_installed = False
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    register_timer = getattr(timers, "register", None)
    if callable(register_timer):
        register_timer(panel_refresh_timer_tick)
        _panel_refresh_timer_installed = True
    _blender.tag_view3d_redraw(bpy)


def remove_visible_refresh_timer(bpy: BpyModuleLike) -> None:
    global _visible_refresh_timer_installed  # noqa: PLW0603 - Blender timer state is module-local.
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    unregister_timer = getattr(timers, "unregister", None)
    if callable(unregister_timer) and is_visible_refresh_timer_registered(bpy):
        try:
            unregister_timer(visible_refresh_timer_tick)
        except ValueError:
            pass
    _visible_refresh_timer_installed = False


def remove_panel_refresh_timer(bpy: BpyModuleLike) -> None:
    global _panel_refresh_timer_installed  # noqa: PLW0603 - Blender timer state is module-local.
    app = getattr(bpy, "app", None)
    timers = getattr(app, "timers", None)
    unregister_timer = getattr(timers, "unregister", None)
    if callable(unregister_timer) and is_panel_refresh_timer_registered(bpy):
        try:
            unregister_timer(panel_refresh_timer_tick)
        except ValueError:
            pass
    _panel_refresh_timer_installed = False
