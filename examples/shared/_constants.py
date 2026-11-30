"""Shared constants for the Nexus UI Web development workspace.

These identifiers are shared by the local panel, status tools, and
calibration helpers. The per-window catalog lives in
:mod:`examples.demos._catalog`.
"""

from __future__ import annotations

_PANEL_LABEL = "Web"
_PANEL_IDNAME = "NEXUS_WEB_UI_PT_webui_panel"
_PANEL_ORDER = 0
_PANEL_CATEGORY = "Web"
_STATUS_PANEL_LABEL = "Status Information"
_STATUS_PANEL_IDNAME = "NEXUS_WEB_UI_PT_status_info"
_STATUS_PANEL_ORDER = 1
_POSITION_PANEL_LABEL = "Position Calibration"
_POSITION_PANEL_IDNAME = "NEXUS_WEB_UI_PT_position_calibration"
_POSITION_PANEL_ORDER = 2
_RETRY_OPERATOR_IDNAME = "nexus_web_ui.webui_retry_detection"
_RESOLVE_SYMBOLS_OPERATOR_IDNAME = "nexus_web_ui.webui_resolve_symbols"
_SELECT_PDB_OPERATOR_IDNAME = "nexus_web_ui.webui_select_pdb_file"
_CLEAR_PDB_OPERATOR_IDNAME = "nexus_web_ui.webui_clear_selected_pdb"
_START_HELPER_OPERATOR_IDNAME = "nexus_web_ui.webui_start_helper"
_STOP_HELPER_OPERATOR_IDNAME = "nexus_web_ui.webui_stop_helper"
_SHOW_DEMO_OPERATOR_IDNAME = "nexus_web_ui.webui_show_demo"
_SHOW_TEXTURE_STUDIO_OPERATOR_IDNAME = "nexus_web_ui.webui_show_texture_studio"
_CALIBRATE_VISIBLE_POSITION_OPERATOR_IDNAME = "nexus_web_ui.webui_calibrate_visible_position"
_VOXEL_WORLD_ROAM_OPERATOR_IDNAME = "nexus_web_ui.voxel_world_roam"
_VISIBLE_REFRESH_INTERVAL_SECONDS = 1.0 / 60.0
_PANEL_REFRESH_INTERVAL_SECONDS = 0.5
_PERFORMANCE_DISPLAY_INTERVAL_SECONDS = 0.5
_ACTIVE_SESSION_STATUSES = frozenset(
    {
        "new",
        "checking",
        "starting_helper",
        "starting_slot",
        "waiting_create_ack",
        "waiting_first_frame",
        "running",
        "hidden",
    }
)
_READY_SESSION_STATUSES = frozenset({"running", "hidden"})
