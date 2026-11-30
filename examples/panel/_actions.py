"""Blender operator actions for the Nexus UI Web development panel.

The panel exposes one generic operator :class:`NEXUS_WEB_UI_OT_webui_show_demo`
whose ``window_key`` property routes to the catalog entry of the same
key. Helper / runtime management operators stay individual because
they have very different lifecycles from a demo window.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypeGuard, cast

from ..demos import _bridge as _demo_bridge
from ..demos._catalog import get_entry
from ..demos.nexus_agent import service as _nexus_agent_service
from ..demos.texture_studio import logic as _texture_studio_logic
from ..i18n import native as _i18n
from ..maintenance.calibration import _requests
from ..maintenance.status import _performance, _refresh, _state
from ..shared import _blender, _surface_adapter
from ..shared._blender_protocols import WindowManagerLike
from ..shared._web_protocols import (
    SessionInfoLike,
    WebRuntimePanelAdapterLike,
)
from . import _surface_host

_GRID_PLACEMENTS = (
    "top_left",
    "top",
    "top_right",
    "left",
    "center",
    "right",
    "bottom_left",
    "bottom",
    "bottom_right",
)
_SYMBOL_PDB_IDENTITY_MISSING = "symbol_pdb_identity_missing"


@dataclass(frozen=True, slots=True)
class _PanelPlacementIntent:
    mode: str = "placement"
    placement: str | None = "center"
    position: tuple[float, float] | None = None
    container: str = "area"
    margin: tuple[float, float] = (0.0, 0.0)
    offset: tuple[float, float] = (0.0, 0.0)
    padding: float = 8.0
    overflow: str = "shift"
    stick: bool = False


class _FilepathOperatorLike(Protocol):
    directory: str
    filepath: str


def _nonnegative_int(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _window_key_from_operator(operator: object) -> str | None:
    key = getattr(operator, "window_key", None)
    if not isinstance(key, str) or not key:
        return None
    return key


def poll_shader_node_editor(cls: object, context: object) -> bool:
    del cls
    return is_shader_node_editor_context(context)


def is_shader_node_editor_context(context: object) -> bool:
    area = getattr(context, "area", None)
    space = getattr(context, "space_data", None)
    if getattr(area, "type", None) != "NODE_EDITOR" or getattr(space, "type", None) != "NODE_EDITOR":
        return False
    return getattr(space, "tree_type", None) == "ShaderNodeTree"


def _operator_placement(operator: object) -> str:
    placement = getattr(operator, "placement", None)
    return placement if isinstance(placement, str) and placement in _GRID_PLACEMENTS else "center"


def _has_new_demo_window_capacity(summary: object | None) -> bool:
    if summary is None:
        return True
    active_count = _nonnegative_int(getattr(summary, "active_count", None))
    max_slots = _nonnegative_int(getattr(summary, "max_slots", None))
    if active_count is None or max_slots is None:
        return False
    if max_slots == 0:
        return True
    return active_count < max_slots


def _compact_message(value: object, *, limit: int = 120) -> str:
    message = " ".join(str(value).split())
    if len(message) <= limit:
        return message
    return f"{message[: limit - 3]}..."


def _runtime_error_code_value(exc: RuntimeError) -> str | None:
    code = getattr(exc, "code", None)
    value = getattr(code, "value", None)
    if isinstance(value, str):
        return value
    if isinstance(code, str):
        return code
    return None


def _set_action_feedback(message: str, *, severity: str = "info") -> None:
    message = _i18n.iface(message)
    if severity == "error":
        _state.set_panel_action_feedback(message, severity="error")
    elif severity == "warning":
        _state.set_panel_action_feedback(message, severity="warning")
    else:
        _state.set_panel_action_feedback(message, severity="info")


def _runtime_notice_feedback() -> tuple[str, str] | None:
    ui_module = _surface_adapter.import_web_ui_module()
    if ui_module is None:
        return None
    notice = ui_module.web_runtime_notice()
    if notice is None or not notice.retryable:
        return None
    message = " ".join(str(notice.message).split())
    if not message:
        return None
    severity = notice.severity if notice.severity in {"info", "warning", "error"} else "info"
    return message, severity


def _clear_action_feedback() -> None:
    _state.set_panel_action_feedback("")


def _helper_status_value(value: object) -> str | None:
    status = getattr(value, "status", None)
    if isinstance(status, str):
        return status
    status_value = getattr(status, "value", None)
    return status_value if isinstance(status_value, str) else None


def _helper_status_message(value: object) -> str:
    status = _helper_status_value(value)
    message = getattr(value, "message", "")
    status_text = _i18n.iface("Unknown") if status is None else status
    if isinstance(message, str) and message:
        return _i18n.format_iface(
            "{status}: {message}",
            status=status_text,
            message=_compact_message(message),
        )
    return status_text


def _ensure_helper_started_for_demo(runtime_adapter: object) -> tuple[bool, str]:
    get_helper_status = getattr(runtime_adapter, "get_helper_status", None)
    start_helper = getattr(runtime_adapter, "start_helper", None)
    if not callable(get_helper_status) or not callable(start_helper):
        return True, ""
    try:
        helper = get_helper_status()
    except RuntimeError as exc:
        return False, _i18n.format_iface(
            "Failed to read background process status: {message}",
            message=_compact_message(exc),
        )
    helper_status = _helper_status_value(helper)
    if helper_status == "running":
        return True, ""
    try:
        started = start_helper()
    except RuntimeError as exc:
        return False, _i18n.format_iface(
            "Failed to start background process: {message}",
            message=_compact_message(exc),
        )
    started_status = _helper_status_value(started)
    if started_status == "running":
        return True, ""
    return False, _i18n.format_iface(
        "Failed to start background process: {message}",
        message=_helper_status_message(started),
    )


def _prepare_demo_local_service(window_key: str) -> tuple[bool, str]:
    """Launch a demo companion service without waiting for readiness."""

    if window_key == _nexus_agent_service.WINDOW_KEY:
        return _nexus_agent_service.prepare_window_open()
    return (True, "")


def _notify_demo_local_service_opened(window_key: str) -> None:
    if window_key == _nexus_agent_service.WINDOW_KEY:
        _nexus_agent_service.notify_window_opened()


def _notify_demo_local_service_closed(window_key: str) -> None:
    if window_key == _nexus_agent_service.WINDOW_KEY:
        _nexus_agent_service.notify_window_closed()


def execute_retry_detection(self: object, context: object) -> set[str]:
    _ = (self, context)
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    clear_state = (
        None
        if runtime_adapter is None
        else getattr(
            runtime_adapter,
            "clear_blender_symbol_resolution_state",
            None,
        )
    )
    if callable(clear_state):
        clear_state()
    if runtime_adapter is not None:
        runtime_adapter.refresh_web_runtime_availability()
    state = _state.get_panel_state()
    if getattr(state, "requires_panel_refresh_timer", False):
        bpy = _blender.load_bpy_module()
        if bpy is not None:
            _refresh.ensure_panel_refresh_timer(bpy)
    _blender.tag_view3d_redraw_from_context(context)
    return {"FINISHED"}


def _is_window_manager_like(value: object) -> TypeGuard[WindowManagerLike]:
    return callable(getattr(value, "fileselect_add", None))


def _refresh_symbol_panel_state(context: object) -> None:
    bpy = _blender.load_bpy_module()
    if bpy is not None:
        _refresh.ensure_panel_refresh_timer(bpy)
    _blender.tag_view3d_redraw_from_context(context)
    _state.get_panel_state()


def execute_select_pdb_file(self: object, context: object) -> set[str]:
    raw_filepath = getattr(self, "filepath", "")
    if not isinstance(raw_filepath, str) or not raw_filepath:
        return {"CANCELLED"}
    pdb_path = Path(raw_filepath).expanduser()
    if pdb_path.name.lower() != "blender.pdb":
        _set_action_feedback("Select a file named blender.pdb.", severity="warning")
        _blender.tag_view3d_redraw_from_context(context)
        _state.get_panel_state()
        return {"CANCELLED"}
    if not pdb_path.is_file():
        _set_action_feedback("The selected blender.pdb file does not exist or cannot be read.", severity="warning")
        _blender.tag_view3d_redraw_from_context(context)
        _state.get_panel_state()
        return {"CANCELLED"}
    pdb_path = pdb_path.resolve(strict=False)
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return {"CANCELLED"}
    try:
        runtime_adapter.remember_selected_pdb_dir(str(pdb_path.parent))
    except RuntimeError as exc:
        if _runtime_error_code_value(exc) == _SYMBOL_PDB_IDENTITY_MISSING:
            message = "The current Blender PDB identity cannot be read, so the blender.pdb directory was not saved."
        else:
            message = _i18n.format_iface(
                "Failed to save the blender.pdb directory: {message}",
                message=_compact_message(exc),
            )
        _set_action_feedback(message, severity="warning")
        _refresh_symbol_panel_state(context)
        return {"CANCELLED"}
    try:
        runtime_adapter.resolve_current_blender_symbols(force=True)
    except RuntimeError as exc:
        _set_action_feedback(
            _i18n.format_iface(
                "The blender.pdb directory was saved, but automatic symbol resolution failed: {message}",
                message=_compact_message(exc),
            ),
            severity="warning",
        )
        _refresh_symbol_panel_state(context)
        return {"CANCELLED"}
    _set_action_feedback(
        "The blender.pdb directory was saved and symbols are being resolved again. "
        "If it still does not match, select the blender.pdb for the current Blender installation."
    )
    _refresh_symbol_panel_state(context)
    return {"FINISHED"}


def execute_clear_selected_pdb(self: object, context: object) -> set[str]:
    _ = self
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return {"CANCELLED"}
    cleared = runtime_adapter.clear_selected_pdb_dir()
    if cleared:
        runtime_adapter.resolve_current_blender_symbols(force=True)
        _set_action_feedback("The selected blender.pdb directory was cleared and symbols are being resolved again.")
    else:
        _set_action_feedback("No blender.pdb directory is currently selected.")
    _refresh_symbol_panel_state(context)
    return {"FINISHED"}


def execute_start_helper(self: object, context: object) -> set[str]:
    _ = (self, context)
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return {"CANCELLED"}
    runtime_adapter.start_helper()
    _state.get_panel_state()
    return {"FINISHED"}


def execute_resolve_symbols(self: object, context: object) -> set[str]:
    _ = self
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return {"CANCELLED"}
    resolve_symbols = getattr(runtime_adapter, "resolve_current_blender_symbols", None)
    if not callable(resolve_symbols):
        return {"CANCELLED"}
    resolve_symbols(force=True)
    _refresh_symbol_panel_state(context)
    return {"FINISHED"}


def execute_stop_helper(self: object, context: object) -> set[str]:
    _ = self
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return {"CANCELLED"}
    try:
        summary = _state.session_summary_from_value(runtime_adapter.get_session_summary())
    except RuntimeError:
        _state.get_panel_state()
        return {"CANCELLED"}
    if summary is not None and summary.active_count > 0:
        _state.get_panel_state()
        return {"CANCELLED"}
    runtime_adapter.stop_helper()
    _performance.reset_draw()
    bpy = _blender.load_bpy_module()
    if bpy is not None:
        _blender.tag_view3d_redraw(bpy)
    _blender.tag_view3d_redraw_from_context(context)
    _state.get_panel_state()
    return {"FINISHED"}


def execute_show_demo(self: object, context: object) -> set[str]:
    window_key = _window_key_from_operator(self)
    if window_key is None:
        _set_action_feedback("Failed to open demo: the button did not provide a window key.", severity="error")
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    return _execute_show_demo_in_area(
        context,
        window_key=window_key,
        area_key=_surface_host.current_view3d_area_key(context),
        container_size=_surface_host.current_view3d_window_region_size(context),
    )


def execute_show_texture_studio(self: object, context: object) -> set[str]:
    _ = self
    if not is_shader_node_editor_context(context):
        return {"CANCELLED"}
    _texture_studio_logic.set_context_source(context)
    return _execute_show_demo_in_area(
        context,
        window_key="texture_studio",
        area_key=_surface_host.current_area_key(context, area_type="NODE_EDITOR"),
        container_size=_surface_host.current_window_region_size(context, area_type="NODE_EDITOR"),
        toggle_existing=False,
        same_type_targets=True,
        refresh_existing=_texture_studio_logic.invalidate_source_state,
    )


def _execute_show_demo_in_area(
    context: object,
    *,
    window_key: str,
    area_key: tuple[int, int] | None,
    container_size: tuple[int, int] | None,
    toggle_existing: bool = True,
    same_type_targets: bool = False,
    refresh_existing: Callable[[], None] | None = None,
) -> set[str]:
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        _set_action_feedback("Failed to open demo: the Web availability module is not loaded.", severity="error")
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    try:
        entry = get_entry(window_key)
    except KeyError:
        _set_action_feedback(
            _i18n.format_iface("Failed to open demo: unknown window {window_key}.", window_key=window_key),
            severity="error",
        )
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    _set_action_feedback(_i18n.format_iface("Opening demo: {name}", name=_i18n.iface(entry.label)))
    _blender.tag_view3d_redraw_from_context(context)
    try:
        summary = _state.session_summary_from_value(runtime_adapter.get_session_summary())
        session = _state.latest_visible_demo_session(summary, window_key=window_key)
        if session is not None:
            if same_type_targets:
                _demo_bridge.close_demo_web_windows(entry.key)
                session = None
            else:
                if not toggle_existing:
                    if entry.bridge_required and _demo_bridge.ensure_demo_webui_actions(window_key) is None:
                        _set_action_feedback(
                            "Failed to refresh demo: action bridge registration failed.", severity="error"
                        )
                        _state.get_panel_state()
                        _blender.tag_view3d_redraw_from_context(context)
                        return {"CANCELLED"}
                    if refresh_existing is not None:
                        refresh_existing()
                    _clear_action_feedback()
                    bpy = _blender.load_bpy_module()
                    if bpy is not None:
                        _refresh.ensure_visible_refresh_timer(bpy)
                    _blender.tag_view3d_redraw_from_context(context)
                    _state.get_panel_state()
                    return {"FINISHED"}
                removed_surface = _demo_bridge.close_demo_web_windows(entry.key)
                if not removed_surface:
                    runtime_adapter.close_session(session.session_id)
                _notify_demo_local_service_closed(window_key)
                _clear_action_feedback()
                _performance.reset_draw()
                bpy = _blender.load_bpy_module()
                if bpy is not None:
                    _blender.tag_view3d_redraw(bpy)
                _blender.tag_view3d_redraw_from_context(context)
                _state.get_panel_state()
                return {"FINISHED"}
    except RuntimeError as exc:
        _set_action_feedback(
            _i18n.format_iface(
                "Failed to open demo: could not read the current session: {message}",
                message=_compact_message(exc),
            ),
            severity="error",
        )
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    if not same_type_targets and not _has_new_demo_window_capacity(summary):
        _set_action_feedback("Failed to open demo: all Web window slots are in use.", severity="warning")
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    _set_action_feedback("Starting background process...")
    _blender.tag_view3d_redraw_from_context(context)
    helper_started, helper_message = _ensure_helper_started_for_demo(runtime_adapter)
    if not helper_started:
        _set_action_feedback(
            _i18n.format_iface("Failed to open demo: {message}", message=helper_message),
            severity="error",
        )
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    if entry.spec is None:
        _set_action_feedback(
            _i18n.format_iface(
                "Failed to open demo: {name} has no window configuration.",
                name=_i18n.iface(entry.label),
            ),
            severity="error",
        )
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    if entry.bridge_required and _demo_bridge.ensure_demo_webui_actions(window_key) is None:
        _set_action_feedback("Failed to open demo: action bridge registration failed.", severity="error")
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    service_ready, service_message = _prepare_demo_local_service(window_key)
    if not service_ready:
        _set_action_feedback(
            _i18n.format_iface("Failed to open demo: {message}", message=service_message),
            severity="error",
        )
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    _set_action_feedback("Creating demo window...")
    _blender.tag_view3d_redraw_from_context(context)
    if same_type_targets:
        open_result = _demo_bridge.open_demo_web_window_targets_result(
            entry.key,
            entry.spec,
            scope="same_type",
            area_type="NODE_EDITOR",
            tree_type="ShaderNodeTree",
            existing="reuse",
        )
    else:
        open_result = _demo_bridge.open_demo_web_window_result(
            entry.key,
            entry.spec,
            area_key=area_key,
            container_size=container_size,
        )
    if not open_result.opened:
        # The window never opened, so the close watch was never armed; stop the
        # companion service here instead of leaking it until Blender exits.
        _notify_demo_local_service_closed(window_key)
        runtime_notice = _runtime_notice_feedback()
        if runtime_notice is not None:
            message, severity = runtime_notice
            _set_action_feedback(message, severity=severity)
        else:
            message = open_result.message or _i18n.iface("Unknown reason")
            _set_action_feedback(
                _i18n.format_iface("Failed to open demo: {message}", message=message),
                severity="error",
            )
        _state.get_panel_state()
        _blender.tag_view3d_redraw_from_context(context)
        return {"CANCELLED"}
    _notify_demo_local_service_opened(window_key)
    _clear_action_feedback()
    bpy = _blender.load_bpy_module()
    if bpy is not None:
        _refresh.ensure_visible_refresh_timer(bpy)
    _blender.tag_view3d_redraw_from_context(context)
    _state.get_panel_state()
    return {"FINISHED"}


def execute_calibrate_visible_position(self: object, context: object) -> set[str]:
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        _state.get_panel_state()
        return {"CANCELLED"}
    try:
        summary = _state.session_summary_from_value(runtime_adapter.get_session_summary())
        session = _state.latest_visible_demo_session(summary)
    except RuntimeError:
        _state.get_panel_state()
        return {"CANCELLED"}
    if session is None:
        _state.get_panel_state()
        return {"CANCELLED"}

    target = _grid_position_from_region(context, session, placement=_operator_placement(self))
    if target is None:
        _state.get_panel_state()
        return {"CANCELLED"}
    x, y = target
    if not _apply_active_demo_position(context, runtime_adapter, session, x=x, y=y):
        _state.get_panel_state()
        return {"CANCELLED"}
    _performance.reset_draw()
    bpy = _blender.load_bpy_module()
    if bpy is not None:
        _refresh.ensure_visible_refresh_timer(bpy)
    _blender.tag_view3d_redraw_from_context(context)
    _state.get_panel_state()
    return {"FINISHED"}


def _grid_position_from_region(
    context: object,
    session: SessionInfoLike,
    *,
    placement: str,
) -> tuple[int, int] | None:
    region_size = _surface_host.current_view3d_window_region_size(context)
    if region_size is None:
        return None
    placement_module = _surface_adapter.import_web_window_placement_module()
    if placement_module is None:
        return None
    region_width, region_height = region_size
    result = placement_module.resolve_web_window_placement(
        container_rect=placement_module.WebHostPlacementRect(0.0, 0.0, float(region_width), float(region_height)),
        window_size=(float(session.rect.width), float(session.rect.height)),
        placement=_PanelPlacementIntent(placement=placement),
    )
    return (int(round(result.x)), int(round(result.y)))


def _apply_active_demo_position(
    context: object,
    runtime_adapter: WebRuntimePanelAdapterLike,
    session: SessionInfoLike,
    *,
    x: int,
    y: int,
) -> bool:
    del context
    window_key = _state.visible_demo_window_key_for_session(session)
    if window_key is None:
        return False
    return _apply_formal_window_position(
        runtime_adapter,
        session,
        x=x,
        y=y,
    )


def _apply_formal_window_position(
    runtime_adapter: WebRuntimePanelAdapterLike,
    session: SessionInfoLike,
    *,
    x: int,
    y: int,
) -> bool:
    updated = _requests.set_visible_session_position(runtime_adapter, session.session_id, x=x, y=y)
    if updated:
        _performance.reset_draw()
    return updated


def _invoke_file_select(self: object, context: object, event: object) -> set[str]:
    _ = event
    window_manager = getattr(context, "window_manager", None)
    if not _is_window_manager_like(window_manager):
        return {"CANCELLED"}
    window_manager.fileselect_add(self)
    return {"RUNNING_MODAL"}


def _current_blender_pdb_paths() -> tuple[str, str] | None:
    bpy = _blender.load_bpy_module()
    app = None if bpy is None else getattr(bpy, "app", None)
    binary_path = getattr(app, "binary_path", None)
    if not isinstance(binary_path, str) or not binary_path:
        return None
    blender_dir = Path(binary_path).expanduser().resolve(strict=False).parent
    return str(blender_dir), str(blender_dir / "blender.pdb")


def invoke_select_pdb_file(self: object, context: object, event: object) -> set[str]:
    pdb_paths = _current_blender_pdb_paths()
    if pdb_paths is not None:
        directory, filepath = pdb_paths
        operator = cast(_FilepathOperatorLike, self)
        operator.directory = directory
        operator.filepath = filepath
    return _invoke_file_select(self, context, event)
