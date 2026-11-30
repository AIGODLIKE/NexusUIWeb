"""Draw the Nexus UI Web development N-panel.

The panel renders one row per :class:`WebUIDemoCatalogEntry`; each
button is backed by the same generic operator
:class:`NEXUS_WEB_UI_OT_webui_show_demo` and is depressed whenever the entry's
window_key appears in ``state.active_demo_keys``.
"""

from __future__ import annotations

from typing import cast

from ..demos import _catalog
from ..demos._catalog import WebUIDemoCatalogEntry
from ..i18n import native as _i18n
from ..maintenance.status import _performance, _refresh, _state
from ..shared import _blender, _surface_adapter
from ..shared._blender_protocols import PanelInstanceLike, UILayoutLike
from ..shared._constants import (
    _CALIBRATE_VISIBLE_POSITION_OPERATOR_IDNAME,
    _CLEAR_PDB_OPERATOR_IDNAME,
    _RESOLVE_SYMBOLS_OPERATOR_IDNAME,
    _RETRY_OPERATOR_IDNAME,
    _SELECT_PDB_OPERATOR_IDNAME,
    _SHOW_DEMO_OPERATOR_IDNAME,
    _START_HELPER_OPERATOR_IDNAME,
    _STOP_HELPER_OPERATOR_IDNAME,
)
from ..shared._panel_state import PanelNotice, WebUIPanelState
from ..shared._web_protocols import SessionInfoLike


def _draw_status_row(
    layout: UILayoutLike,
    *,
    label: str,
    value: str,
    icon: str = "NONE",
) -> None:
    row = layout.row(align=True)
    row.label(text=f"{_i18n.iface(label)}: {_i18n.iface(value)}", icon=icon)


def _clip_status_text(value: str, *, limit: int = 118) -> str:
    compact = " ".join(value.split())
    if len(compact) <= limit:
        return compact
    return f"{compact[: limit - 3]}..."


def _status_text_chunks(value: str, *, limit: int = 118) -> tuple[str, ...]:
    remaining = " ".join(value.split())
    chunks: list[str] = []
    while len(remaining) > limit:
        split_at = max(
            remaining.rfind("; ", 0, limit),
            remaining.rfind(" ", 0, limit),
        )
        if split_at < limit // 2:
            split_at = limit
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    return tuple(chunks)


def _ready_icon(ready: bool) -> str:
    return "CHECKMARK" if ready else "ERROR"


def _notice_icon(notice: PanelNotice) -> str:
    if notice.severity == "info":
        return "INFO"
    return "ERROR"


def _draw_optional_status_row(layout: UILayoutLike, *, label: str, value: str | None) -> None:
    if value is None or value == "":
        return
    _draw_status_row(layout, label=label, value=_clip_status_text(value), icon="INFO")


def _draw_optional_status_rows(layout: UILayoutLike, *, label: str, value: str | None) -> None:
    if value is None or value == "":
        return
    for index, chunk in enumerate(_status_text_chunks(value)):
        row_label = label if index == 0 else _i18n.format_iface("{label} (continued)", label=_i18n.iface(label))
        _draw_status_row(layout, label=row_label, value=chunk, icon="INFO")


def _format_panel_fps(value: float | None) -> str:
    if value is None:
        return "--"
    return str(max(0, round(value)))


def _iter_catalog_entries() -> tuple[WebUIDemoCatalogEntry, ...]:
    """Return the current catalog entries, lazy-loading on first call.

    Always reaches the live catalog through :func:`_catalog.iter_entries`
    so the panel does not capture a stale empty tuple at import time.

    Tests can monkey-patch the module-level :data:`WEBUI_DEMO_CATALOG`
    to a non-empty tuple and the iterator will honour it before falling
    back to the live catalog.
    """

    patched = globals().get("WEBUI_DEMO_CATALOG")
    if patched:
        return patched  # type: ignore[no-any-return]
    return _catalog.iter_entries()


# Module-level slot that tests can monkey-patch to a non-empty tuple
# before drawing. Production code never sets it; the iterator above falls
# through to the live catalog when this stays empty.
WEBUI_DEMO_CATALOG: tuple[WebUIDemoCatalogEntry, ...] = ()


def _draw_performance_info(layout: UILayoutLike, state: WebUIPanelState) -> None:
    snapshot = _performance.snapshot(state)
    performance_box = layout.box()
    performance_box.label(text="Performance", icon="NONE")
    draw_text = _format_panel_fps(snapshot.draw_fps)
    performance_box.label(text=_i18n.format_iface("Frame Rate: {value}", value=draw_text), icon="NONE")
    cef_text = _format_panel_fps(snapshot.cef_fps)
    performance_box.label(text=_i18n.format_iface("CEF Frame Rate: {value}", value=cef_text), icon="NONE")
    performance_box.label(
        text=_i18n.format_iface(
            "Frame: {value}",
            value=_format_frame_texture_size(
                surface_size=snapshot.surface_size,
                texture_size=snapshot.texture_size,
            ),
        ),
        icon="NONE",
    )


def _draw_demo_row(
    layout: UILayoutLike,
    entry: WebUIDemoCatalogEntry,
    *,
    active: bool,
) -> None:
    row = layout.row(align=True)
    # The operator's ``window_key`` StringProperty routes the click to
    # the catalog entry of the same key. ``depress`` reflects the
    # active_demo_keys machine identity so the rendering layer never
    # relies on per-window hard-coded booleans.
    row.operator(
        _SHOW_DEMO_OPERATOR_IDNAME,
        text=entry.label,
        icon=entry.icon,
        depress=active,
    ).window_key = entry.key


def _draw_top_actions(layout: UILayoutLike, state: WebUIPanelState) -> None:
    action_box = layout.box()
    action_box.label(text="Example Windows", icon="WINDOW")
    if not state.demo_enabled and not state.active_demo_keys:
        return
    active_keys = set(state.active_demo_keys)
    for entry in _iter_catalog_entries():
        if not entry.show_in_panel:
            continue
        _draw_demo_row(action_box, entry, active=entry.key in active_keys)


def _draw_action_feedback(layout: UILayoutLike, state: WebUIPanelState) -> None:
    message = None if state.action_message is None else _i18n.iface(state.action_message)
    if message is None:
        return
    ui_module = _surface_adapter.import_web_ui_module()
    if ui_module is not None and ui_module.draw_ui_message(
        layout,
        message,
        code="demo_action_feedback",
        severity=state.action_severity,
        width=56,
    ):
        return
    icon = "ERROR" if state.action_severity == "error" else "INFO"
    fallback_box = layout.box()
    fallback_box.label(text=message, icon=icon)


def _draw_runtime_package_notice(layout: UILayoutLike, state: WebUIPanelState) -> None:
    notice = state.runtime_package_notice
    if notice is None:
        return
    ui_module = _surface_adapter.import_web_ui_module()
    if ui_module is not None and ui_module.draw_ui_message(
        layout,
        "\n".join(_i18n.iface(line) for line in notice.lines),
        code="runtime_package_notice",
        severity=notice.severity,
        title=_i18n.iface(notice.title),
        width=36,
    ):
        return
    notice_box = layout.box()
    first_line = True
    for raw_line in (_i18n.iface(notice.title), *(_i18n.iface(line) for line in notice.lines)):
        for line in _status_text_chunks(raw_line, limit=56):
            notice_box.label(text=line, icon=_notice_icon(notice) if first_line else "NONE")
            first_line = False


def _draw_bottom_controls(
    layout: UILayoutLike,
    state: WebUIPanelState,
    *,
    window_manager: object | None = None,
) -> None:
    del window_manager
    if state.stop_helper_action_label is None:
        return
    controls_box = layout.box()
    _draw_stop_helper_action(controls_box, state)


def _draw_status_info_content(layout: UILayoutLike, state: WebUIPanelState) -> None:
    snapshot = _performance.snapshot(state)
    overall_box = layout.box()
    overall_box.label(text="Overall Status", icon=_ready_icon(state.web_runtime_available))
    _draw_status_row(
        overall_box,
        label="Status",
        value=_clip_status_text(state.message),
        icon=_ready_icon(state.web_runtime_available),
    )
    _draw_optional_status_row(overall_box, label="Details", value=state.detail)
    if snapshot.last_failure is not None:
        _draw_status_row(
            overall_box,
            label="Last Failure",
            value=_clip_status_text(snapshot.last_failure),
            icon="ERROR",
        )
    if snapshot.last_error is not None:
        _draw_status_row(
            overall_box,
            label="Last Error",
            value=_clip_status_text(snapshot.last_error),
            icon="ERROR",
        )

    runtime_box = layout.box()
    runtime_box.label(text="Runtime Status", icon="INFO")
    _draw_status_row(
        runtime_box,
        label="Runtime Package",
        value=state.runtime_package_status,
        icon=_ready_icon(state.runtime_package_ready),
    )
    _draw_status_row(
        runtime_box,
        label="Native Bridge",
        value=state.native_bridge_status,
        icon=_ready_icon(state.native_bridge_ready),
    )
    _draw_status_row(
        runtime_box,
        label="Background Process",
        value=state.helper_status,
        icon=_ready_icon(state.helper_ready),
    )
    _draw_status_row(
        runtime_box,
        label="Session/Slot",
        value=f"{_i18n.iface(state.session_status)} / {_i18n.iface(state.slot_status)}",
        icon=_ready_icon(state.session_ready and state.slot_ready),
    )
    if not state.symbol_ready or state.symbol_status != "Not Required":
        _draw_status_row(
            runtime_box,
            label="Symbol Resolution",
            value=state.symbol_status,
            icon=_ready_icon(state.symbol_ready),
        )

    diagnostic_items = (
        ("Runtime Details", state.web_runtime_detail if not state.web_runtime_ready else ""),
        ("Background Pool", state.helper_pool_status if not state.helper_ready else ""),
        ("Symbol Details", state.symbol_detail),
    )
    if any(value for _label, value in diagnostic_items):
        diagnostics_box = layout.box()
        diagnostics_box.label(text="Diagnostics", icon="INFO")
        for label, value in diagnostic_items:
            if label == "Symbol Details":
                _draw_optional_status_rows(diagnostics_box, label=label, value=value)
            else:
                _draw_optional_status_row(diagnostics_box, label=label, value=value)


def _draw_plugin_scale_control(layout: UILayoutLike, *, window_manager: object | None = None) -> None:
    debug_props = _blender.examples_debug_props_from_window_manager(window_manager)
    if debug_props is None:
        return
    scale_row = layout.row(align=True)
    scale_row.prop(debug_props, "scale_factor")


def _format_size(size: tuple[int, int] | None) -> str:
    if size is None:
        return "--"
    return f"{size[0]} x {size[1]}"


def _format_frame_texture_size(
    *,
    surface_size: tuple[int, int] | None,
    texture_size: tuple[int, int] | None,
) -> str:
    surface_text = _format_size(surface_size)
    if texture_size is None or texture_size == surface_size:
        return surface_text
    return f"{surface_text} / {_i18n.format_iface('Texture {value}', value=_format_size(texture_size))}"


def _draw_size_status(layout: UILayoutLike, state: WebUIPanelState) -> None:
    status_box = layout.box()
    _draw_status_row(status_box, label="Size Source", value="Host Declaration")
    active_css_size = state.active_css_viewport_size
    if active_css_size is None:
        target = state.active_demo_key or "interaction_lab"
        try:
            size_plan = _catalog.demo_size_plan(target=target)
        except KeyError:
            size_plan = _catalog.demo_size_plan(target="interaction_lab")
        active_css_size = (size_plan.width, size_plan.height)
    _draw_status_row(status_box, label="CSS Viewport", value=_format_size(active_css_size))
    _draw_status_row(status_box, label="Display Size", value=_format_size(state.active_draw_size))
    scale_factor = state.active_scale_factor
    scale_text = "--" if scale_factor is None else f"{scale_factor:.2f}"
    _draw_status_row(status_box, label="Device Scale", value=scale_text)


def _draw_position_calibration_controls(
    layout: UILayoutLike,
    state: WebUIPanelState,
    *,
    window_manager: object | None = None,
) -> None:
    _draw_size_status(layout, state)
    _draw_plugin_scale_control(layout, window_manager=window_manager)
    active_session = None if state.active_session is None else cast(SessionInfoLike, state.active_session)
    rect_text = "--" if active_session is None else f"{active_session.rect.x}, {active_session.rect.y}"
    _draw_status_row(layout, label="Current Position", value=rect_text)
    grid_enabled = active_session is not None
    _draw_grid_placement_row(
        layout,
        ("top_left", "top", "top_right"),
        ("Top Left", "Top", "Top Right"),
        enabled=grid_enabled,
    )
    _draw_grid_placement_row(
        layout,
        ("left", "center", "right"),
        ("Middle Left", "Center", "Middle Right"),
        enabled=grid_enabled,
    )
    _draw_grid_placement_row(
        layout,
        ("bottom_left", "bottom", "bottom_right"),
        ("Bottom Left", "Bottom", "Bottom Right"),
        enabled=grid_enabled,
    )


def _draw_grid_placement_row(
    layout: UILayoutLike,
    placements: tuple[str, str, str],
    labels: tuple[str, str, str],
    *,
    enabled: bool,
) -> None:
    row = layout.row(align=True)
    row.enabled = enabled
    for placement, label in zip(placements, labels, strict=True):
        operator = row.operator(_CALIBRATE_VISIBLE_POSITION_OPERATOR_IDNAME, text=label, icon="SNAP_FACE_CENTER")
        operator.action = "place"
        operator.placement = placement


def _draw_management_actions(layout: UILayoutLike, state: WebUIPanelState) -> None:
    resolve_label = state.resolve_symbols_action_label
    pdb_label = state.select_pdb_action_label
    clear_pdb_label = state.clear_pdb_action_label
    if resolve_label is None and pdb_label is None and clear_pdb_label is None:
        return
    resolve_row = layout.row(align=True)
    if resolve_label is not None:
        resolve_row.operator(_RESOLVE_SYMBOLS_OPERATOR_IDNAME, text=resolve_label, icon="FILE_REFRESH")
    if pdb_label is not None:
        resolve_row.operator(_SELECT_PDB_OPERATOR_IDNAME, text=pdb_label, icon="FILE_FOLDER")
    if clear_pdb_label is not None:
        resolve_row.operator(_CLEAR_PDB_OPERATOR_IDNAME, text=clear_pdb_label, icon="TRASH")


def _draw_bottom_management_actions(layout: UILayoutLike, state: WebUIPanelState) -> None:
    action_label = state.primary_action_label
    start_label = state.start_helper_action_label
    if action_label is None and start_label is None:
        return
    action_box = layout.box()
    if action_label is not None:
        action_row = action_box.row(align=True)
        action_row.operator(_RETRY_OPERATOR_IDNAME, text=action_label, icon="FILE_REFRESH")
    if start_label is not None:
        start_row = action_box.row(align=True)
        start_row.operator(_START_HELPER_OPERATOR_IDNAME, text=start_label, icon="PLAY")


def _draw_stop_helper_action(layout: UILayoutLike, state: WebUIPanelState) -> None:
    stop_label = state.stop_helper_action_label
    if stop_label is None:
        return
    stop_row = layout.row(align=True)
    stop_row.operator(_STOP_HELPER_OPERATOR_IDNAME, text=stop_label, icon="PAUSE")


def _draw_panel_content(
    layout: UILayoutLike,
    state: WebUIPanelState | None = None,
    *,
    window_manager: object | None = None,
) -> None:
    """Render the panel content without depending on a real ``bpy`` context.

    Unit tests exercise this pure drawing path directly. The live ``bpy``
    panel uses :func:`draw_blender_panel` instead.
    """

    current_state = _state.get_panel_state() if state is None else state
    _draw_top_actions(layout, current_state)
    _draw_action_feedback(layout, current_state)
    _draw_runtime_package_notice(layout, current_state)
    _draw_performance_info(layout, current_state)
    _draw_management_actions(layout, current_state)
    _draw_bottom_controls(layout, current_state, window_manager=window_manager)
    _draw_bottom_management_actions(layout, current_state)


def _ensure_refresh_timers(state: WebUIPanelState) -> None:
    if state.requires_visible_refresh_timer:
        bpy = _blender.load_bpy_module()
        if bpy is not None:
            _refresh.ensure_visible_refresh_timer(bpy)
    if state.requires_panel_refresh_timer:
        bpy = _blender.load_bpy_module()
        if bpy is not None:
            _refresh.ensure_panel_refresh_timer(bpy)


def draw_blender_panel(self: object, context: object) -> None:
    panel = cast(PanelInstanceLike, self)
    state = _state.get_panel_state()
    window_manager = getattr(context, "window_manager", None)
    _draw_panel_content(panel.layout, state, window_manager=window_manager)
    _ensure_refresh_timers(state)


def draw_status_info_panel(self: object, context: object) -> None:
    del context
    panel = cast(PanelInstanceLike, self)
    state = _state.get_panel_state()
    _draw_status_info_content(panel.layout, state)
    _ensure_refresh_timers(state)


def draw_position_calibration_panel(self: object, context: object) -> None:
    panel = cast(PanelInstanceLike, self)
    state = _state.get_panel_state()
    window_manager = getattr(context, "window_manager", None)
    _draw_position_calibration_controls(panel.layout, state, window_manager=window_manager)
    _ensure_refresh_timers(state)
