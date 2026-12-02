"""Demo WebUI action registration for the local Nexus UI Web page."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TypeGuard, cast

from ..i18n import native as _i18n
from ..i18n import web as _i18n_web
from ..shared import _blender, _surface_adapter
from ..shared._web_protocols import DemoWebPluginLike, DemoWebUIBridgeLike, WebWindowSpecLike
from . import _catalog
from ._catalog import _PANEL_PLUGIN_ID as _DEMO_PLUGIN_ID
from .framework_tour import bridge as _framework_tour_bridge
from .interaction_lab import bridge as _interaction_lab_bridge
from .nexus_agent import web_bridge as _nexus_agent_bridge
from .texture_studio import bridge as _texture_studio_bridge
from .voxel_world import bridge as _voxel_world_bridge

_demo_web_plugins: dict[str, DemoWebPluginLike] = {}
_configured_demo_bridges: dict[str, DemoWebUIBridgeLike] = {}
_runtime_requirement_plugin: DemoWebPluginLike | None = None
_RUNTIME_REQUIREMENT_CLIENT_KEY = f"{_DEMO_PLUGIN_ID}.runtime_requirement"

_BRIDGE_CONFIGURERS: dict[str, Callable[[DemoWebUIBridgeLike], None]] = {
    "interaction_lab": _interaction_lab_bridge.configure,
    "nexus_agent": _nexus_agent_bridge.configure,
    "framework_tour": _framework_tour_bridge.configure,
    "texture_studio": _texture_studio_bridge.configure,
    "voxel_world": _voxel_world_bridge.configure,
}
_BRIDGE_UNBINDERS: dict[str, Callable[[], None]] = {
    "framework_tour": _framework_tour_bridge.unbind,
    "texture_studio": _texture_studio_bridge.unbind,
    "voxel_world": _voxel_world_bridge.unbind,
}


@dataclass(frozen=True, slots=True)
class DemoWebUIClient:
    plugin_id: str
    client_key: str


@dataclass(frozen=True, slots=True)
class DemoWindowOpenResult:
    opened: bool
    message: str = ""


def ensure_demo_webui_actions(window_key: str) -> DemoWebUIClient | None:
    """Register only one demo's actions on its independently owned bridge."""

    plugin = _demo_plugin(window_key)
    if plugin is None:
        return None
    demo_client = _demo_client_from_plugin(plugin)
    try:
        bridge = plugin.bridge()
        if not _is_webui_bridge_like(bridge):
            raise RuntimeError("Web package returned an invalid action bridge.")
        if bridge is _configured_demo_bridges.get(window_key):
            return demo_client
        try:
            _configure_demo_bridge(window_key, bridge)
        except RuntimeError as registration_error:
            bridge.dispose()
            replacement = plugin.bridge()
            if not _is_webui_bridge_like(replacement):
                raise RuntimeError("Web package returned an invalid replacement action bridge.") from registration_error
            _configure_demo_bridge(window_key, replacement)
            bridge = replacement
    except (RuntimeError, ModuleNotFoundError):
        _discard_failed_demo_webui_client(window_key)
        return None
    _configured_demo_bridges[window_key] = bridge
    return demo_client


def _discard_failed_demo_webui_client(window_key: str) -> None:
    """Best-effort rollback; a failed dispose stays registered for shutdown retry."""

    try:
        _dispose_demo_webui_client(window_key)
    except RuntimeError:
        return


def _configure_demo_bridge(window_key: str, bridge: DemoWebUIBridgeLike) -> None:
    """Populate one fresh bridge with only its owning demo's capabilities."""

    entry = _catalog.get_entry(window_key)
    if entry.i18n_domain is not None:
        _i18n_web.register_state(bridge, entry.i18n_domain)

    configure = _BRIDGE_CONFIGURERS.get(window_key)
    if configure is not None:
        configure(bridge)
        return
    if entry.i18n_domain is not None:
        return
    raise RuntimeError(f"Demo does not declare a custom action bridge: {window_key}")


def open_demo_web_window_result(
    window_key: str,
    spec: WebWindowSpecLike,
    *,
    area_key: tuple[int, int] | None = None,
    container_size: tuple[int, int] | None = None,
) -> DemoWindowOpenResult:
    """Open an N-panel demo through the formal Nexus Web host."""

    web_package = _surface_adapter.import_web_package()
    if web_package is None:
        return DemoWindowOpenResult(False, _i18n.iface("The Web package is not loaded."))
    try:
        entry = _catalog.get_entry(window_key)
    except KeyError:
        return DemoWindowOpenResult(
            False,
            _i18n.format_iface("Unknown demo: {window_key}", window_key=window_key),
        )
    plugin = _demo_plugin(window_key)
    if plugin is None:
        return DemoWindowOpenResult(False, _i18n.iface("The Web package is not loaded."))
    default_root = _catalog.root_path_for_entry(entry)
    container_rect = None
    if container_size is not None:
        container_rect = (0.0, 0.0, float(container_size[0]), float(container_size[1]))
    try:
        web_package.open_window(
            plugin_id=_DEMO_PLUGIN_ID,
            client_key=plugin.client_key,
            window_key=window_key,
            spec=spec,
            default_root=default_root,
            display_scale_multiplier=_blender.current_examples_scale_multiplier(),
            area_key=area_key,
            container_rect=container_rect,
            replace_existing=True,
        )
    except RuntimeError as exc:
        try:
            _dispose_demo_webui_client(window_key)
        except RuntimeError as cleanup_error:
            exc.add_note(f"Demo client cleanup failed: {cleanup_error}")
        return DemoWindowOpenResult(False, _compact_exception_message(exc))
    _notify_demo_opened(window_key)
    return DemoWindowOpenResult(True)


def open_demo_web_window_targets_result(
    window_key: str,
    spec: WebWindowSpecLike,
    *,
    scope: str,
    area_type: str | None = None,
    space_type: str | None = None,
    tree_type: str | None = None,
    existing: str = "reuse",
) -> DemoWindowOpenResult:
    """Open a demo through the target-aware Web window API."""

    web_package = _surface_adapter.import_web_package()
    if web_package is None:
        return DemoWindowOpenResult(False, _i18n.iface("The Web package is not loaded."))
    try:
        entry = _catalog.get_entry(window_key)
    except KeyError:
        return DemoWindowOpenResult(
            False,
            _i18n.format_iface("Unknown demo: {window_key}", window_key=window_key),
        )
    plugin = _demo_plugin(window_key)
    if plugin is None:
        return DemoWindowOpenResult(False, _i18n.iface("The Web package is not loaded."))
    default_root = _catalog.root_path_for_entry(entry)
    try:
        target = web_package.area_target(
            scope=scope,
            area_type=area_type,
            space_type=space_type,
            tree_type=tree_type,
            existing=existing,
        )
        result = web_package.open_window_targets(
            plugin_id=_DEMO_PLUGIN_ID,
            client_key=plugin.client_key,
            window_key=window_key,
            spec=spec,
            target=target,
            default_root=default_root,
            display_scale_multiplier=_blender.current_examples_scale_multiplier(),
        )
    except RuntimeError as exc:
        try:
            _dispose_demo_webui_client(window_key)
        except RuntimeError as cleanup_error:
            exc.add_note(f"Demo client cleanup failed: {cleanup_error}")
        return DemoWindowOpenResult(False, _compact_exception_message(exc))
    instances = _result_instances(result)
    opened = tuple(item for item in instances if bool(getattr(item, "ok", False)))
    if not opened:
        message = _target_open_message(instances)
        try:
            _dispose_demo_webui_client(window_key)
        except RuntimeError as cleanup_error:
            message = _i18n.format_iface(
                "{message}; demo client cleanup failed: {error}",
                message=message,
                error=cleanup_error,
            )
        return DemoWindowOpenResult(False, message)
    if len(opened) != len(instances):
        _notify_demo_opened(window_key)
        return DemoWindowOpenResult(True, _target_open_message(instances))
    _notify_demo_opened(window_key)
    return DemoWindowOpenResult(True)


def _target_open_message(instances: tuple[object, ...]) -> str:
    if not instances:
        return _i18n.iface("No matching target area could be opened.")
    opened_count = sum(1 for item in instances if bool(getattr(item, "ok", False)))
    failed_messages = tuple(
        str(message)
        for item in instances
        if not bool(getattr(item, "ok", False))
        for message in (getattr(item, "message", ""),)
        if message
    )
    if failed_messages:
        return _i18n.format_iface(
            "Some target windows opened: {opened}/{total}; {message}",
            opened=opened_count,
            total=len(instances),
            message=failed_messages[0],
        )
    return _i18n.format_iface(
        "Some target windows opened: {opened}/{total}.",
        opened=opened_count,
        total=len(instances),
    )


def _result_instances(result: object) -> tuple[object, ...]:
    raw_instances = getattr(result, "instances", ())
    if isinstance(raw_instances, tuple):
        return cast(tuple[object, ...], raw_instances)
    return ()


def _compact_exception_message(exc: RuntimeError, *, limit: int = 140) -> str:
    message = " ".join(str(exc).split())
    if not message:
        message = type(exc).__name__
    return message if len(message) <= limit else f"{message[: limit - 3]}..."


def close_demo_web_window(window_key: str) -> bool:
    """Close a formal N-panel demo WebWindow by its unqualified key."""

    plugin = _existing_demo_plugin(window_key)
    if plugin is None:
        return False
    try:
        result = plugin.close_window(window_key)
    except RuntimeError:
        return False
    closed = bool(getattr(result, "closed", False))
    try:
        disposed = _dispose_demo_webui_client(window_key)
    except RuntimeError:
        return closed
    return disposed or closed


def close_demo_web_windows(window_key: str) -> bool:
    """Close all formal N-panel demo WebWindows in one logical group."""

    web_package = _surface_adapter.import_web_package()
    plugin = _existing_demo_plugin(window_key)
    if web_package is None or plugin is None:
        return False
    try:
        result = web_package.close_windows(
            plugin_id=_DEMO_PLUGIN_ID,
            client_key=plugin.client_key,
            logical_window_key=window_key,
        )
    except RuntimeError:
        return close_demo_web_window(window_key)
    instances = _result_instances(result)
    if not instances:
        return close_demo_web_window(window_key)
    closed = any(bool(getattr(item, "closed", False)) for item in instances)
    try:
        disposed = _dispose_demo_webui_client(window_key)
    except RuntimeError:
        return closed
    return disposed or closed


def unregister_demo_webui_client() -> bool:
    """Release every demo client and the panel's runtime requirement."""

    _framework_tour_bridge.reset_tasks_and_progress()
    errors: list[RuntimeError] = []
    try:
        released = unregister_demo_window_clients()
    except RuntimeError as exc:
        released = False
        errors.append(exc)
    try:
        released = _dispose_runtime_requirement_plugin() or released
    except RuntimeError as exc:
        errors.append(exc)
    if errors:
        for error in errors[1:]:
            errors[0].add_note(f"Additional demo client cleanup failed: {error}")
        raise errors[0]
    return released


def unregister_demo_window_clients() -> bool:
    """Release per-window demo clients while preserving the panel requirement."""

    released = False
    errors: list[RuntimeError] = []
    owned_window_keys = tuple(_demo_web_plugins)
    for window_key in owned_window_keys:
        try:
            released = _dispose_demo_webui_client(window_key) or released
        except RuntimeError as exc:
            errors.append(exc)
    for window_key, unbind in _BRIDGE_UNBINDERS.items():
        if window_key not in owned_window_keys:
            unbind()
    if errors:
        for error in errors[1:]:
            errors[0].add_note(f"Additional demo client cleanup failed: {error}")
        raise errors[0]
    return released


def register_demo_webui_client() -> None:
    """Bind the panel's runtime requirement without opening a Web window."""

    global _runtime_requirement_plugin

    existing = _runtime_requirement_plugin
    if existing is not None and not existing.disposed:
        return
    if existing is not None:
        _runtime_requirement_plugin = None
    web_package = _surface_adapter.import_web_package()
    if web_package is None:
        raise RuntimeError("The development panel cannot bind its Nexus Web runtime requirement.")
    candidate = web_package.bind(
        _DEMO_PLUGIN_ID,
        client_key=_RUNTIME_REQUIREMENT_CLIENT_KEY,
    )
    if not _is_web_plugin_like(candidate):
        dispose = getattr(candidate, "dispose", None)
        if callable(dispose):
            dispose()
        raise RuntimeError("Web package returned an invalid runtime-requirement plugin facade.")
    _runtime_requirement_plugin = candidate


def _dispose_runtime_requirement_plugin() -> bool:
    global _runtime_requirement_plugin

    plugin = _runtime_requirement_plugin
    if plugin is None:
        return False
    plugin.dispose()
    _runtime_requirement_plugin = None
    return True


def abandon_demo_for_file_load() -> None:
    """Drop demo state that cannot survive Blender replacing the current file."""

    _framework_tour_bridge.reset_tasks_and_progress()
    _voxel_world_bridge.abandon_for_file_load()


def _notify_demo_opened(window_key: str) -> None:
    if window_key == "voxel_world":
        _voxel_world_bridge.on_opened(lambda: _dispose_demo_webui_client(window_key))


def _demo_client_from_plugin(plugin: DemoWebPluginLike) -> DemoWebUIClient:
    return DemoWebUIClient(plugin_id=_DEMO_PLUGIN_ID, client_key=plugin.client_key)


def _demo_client_key(window_key: str) -> str:
    return f"{_DEMO_PLUGIN_ID}.{window_key}"


def _existing_demo_plugin(window_key: str) -> DemoWebPluginLike | None:
    existing = _demo_web_plugins.get(window_key)
    if existing is not None and not existing.disposed:
        return existing
    if existing is not None:
        _demo_web_plugins.pop(window_key, None)
        _configured_demo_bridges.pop(window_key, None)
        _unbind_demo_callbacks(window_key)
    return None


def _demo_plugin(window_key: str) -> DemoWebPluginLike | None:
    existing = _existing_demo_plugin(window_key)
    if existing is not None:
        return existing
    web_package = _surface_adapter.import_web_package()
    if web_package is None:
        return None
    try:
        candidate = web_package.bind(
            _DEMO_PLUGIN_ID,
            client_key=_demo_client_key(window_key),
        )
    except RuntimeError:
        return None
    if not _is_web_plugin_like(candidate):
        raise RuntimeError("Web package returned an invalid plugin facade.")
    _demo_web_plugins[window_key] = candidate
    return candidate


def _dispose_demo_webui_client(window_key: str) -> bool:
    plugin = _existing_demo_plugin(window_key)
    if plugin is None:
        return False
    plugin.dispose()
    try:
        _unbind_demo_callbacks(window_key)
    finally:
        _demo_web_plugins.pop(window_key, None)
        _configured_demo_bridges.pop(window_key, None)
    return True


def _unbind_demo_callbacks(window_key: str) -> None:
    unbind = _BRIDGE_UNBINDERS.get(window_key)
    if unbind is not None:
        unbind()


def _is_web_plugin_like(value: object) -> TypeGuard[DemoWebPluginLike]:
    client_key = getattr(value, "client_key", None)
    return (
        isinstance(client_key, str)
        and bool(client_key)
        and isinstance(getattr(value, "disposed", None), bool)
        and callable(getattr(value, "bridge", None))
        and callable(getattr(value, "close_window", None))
        and callable(getattr(value, "dispose", None))
    )


def _is_webui_bridge_like(value: object) -> TypeGuard[DemoWebUIBridgeLike]:
    state = getattr(value, "state", None)
    event = getattr(value, "event", None)
    resource = getattr(value, "resource", None)
    return (
        callable(getattr(value, "action", None))
        and callable(getattr(value, "dispose", None))
        and callable(state)
        and callable(getattr(state, "invalidate", None))
        and callable(getattr(event, "emit", None))
        and callable(getattr(resource, "image", None))
    )


__all__ = [
    "DemoWebUIClient",
    "abandon_demo_for_file_load",
    "close_demo_web_window",
    "close_demo_web_windows",
    "ensure_demo_webui_actions",
    "open_demo_web_window_targets_result",
    "register_demo_webui_client",
    "unregister_demo_webui_client",
    "unregister_demo_window_clients",
]
