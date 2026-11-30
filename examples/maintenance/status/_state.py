"""Translate Web runtime availability into the examples panel state."""

from __future__ import annotations

from dataclasses import dataclass, replace

from ...i18n import native as _i18n
from ...shared import _surface_adapter
from ...shared._constants import (
    _ACTIVE_SESSION_STATUSES,
    _READY_SESSION_STATUSES,
)
from ...shared._panel_state import PanelNotice, PanelSeverity, WebUIPanelState
from ...shared._web_protocols import (
    AvailabilityLike,
    SessionInfoLike,
    SessionSummaryLike,
)
from . import _session
from ._extractors import (
    _blocker_codes,
    _diagnostic_items,
    _first_matching_code,
    _has_symbol_preparation_progress,
    _helper_info,
    _progress_items,
    _runtime_info,
    _runtime_package_info,
)
from ._labels import (
    _SESSION_STATUS_LABELS,
    _SLOT_STATUS_LABELS,
    display_blocker,
    display_reason,
)
from ._subsystems import (
    _helper_status,
    _native_bridge_status,
    _runtime_package_status,
    _symbol_status,
    _web_runtime_status,
)


@dataclass(frozen=True, slots=True)
class _PanelActionFeedback:
    severity: PanelSeverity
    message: str


_panel_action_feedback: _PanelActionFeedback | None = None

_SELECT_PDB_ACTION_LABEL = "Select blender.pdb"
_RUNTIME_PACKAGE_NOTICE_CODES = (
    "runtime_package_missing",
    "runtime_package_download_required",
    "runtime_package_upgrade_required",
    "runtime_package_incompatible",
    "runtime_package_platform_mismatch",
    "runtime_package_corrupt",
    "runtime_data_path_error",
)
_RUNTIME_PACKAGE_NOTICE_STATUSES = (
    "missing",
    "download_required",
    "upgrade_required",
    "incompatible",
    "platform_mismatch",
    "corrupt",
    "runtime_data_path_error",
)
_RUNTIME_PACKAGE_STATUS_TO_CODE = {
    "missing": "runtime_package_missing",
    "download_required": "runtime_package_download_required",
    "upgrade_required": "runtime_package_upgrade_required",
    "incompatible": "runtime_package_incompatible",
    "platform_mismatch": "runtime_package_platform_mismatch",
    "corrupt": "runtime_package_corrupt",
    "runtime_data_path_error": "runtime_data_path_error",
}


def _runtime_package_notice(availability: AvailabilityLike, codes: frozenset[str]) -> PanelNotice | None:
    package = _runtime_package_info(availability)
    package_code: str | None = None
    if package is not None and package.status in _RUNTIME_PACKAGE_NOTICE_STATUSES:
        package_code = _RUNTIME_PACKAGE_STATUS_TO_CODE.get(package.status)
    if package_code is None:
        package_code = _first_matching_code(codes, _RUNTIME_PACKAGE_NOTICE_CODES)
    if package_code is None:
        return None
    if package_code in {
        "runtime_package_missing",
        "runtime_package_download_required",
        "runtime_package_upgrade_required",
    }:
        return PanelNotice(
            severity="warning",
            title="A compatible Web runtime package is required.",
            lines=(
                "Use the runtime download card to install a matching package.",
                "A matching local ZIP can also be installed offline.",
                "Then click Retry.",
            ),
        )
    if package_code == "runtime_data_path_error":
        return PanelNotice(
            severity="error",
            title="Runtime data path is not writable.",
            lines=("Check local permissions, then retry.",),
        )
    return PanelNotice(
        severity="error",
        title="Web runtime package is not usable.",
        lines=(
            "Use the runtime download card to install a matching package.",
            "A matching local ZIP can also be installed offline.",
            "Then click Retry.",
        ),
    )


def set_panel_action_feedback(message: str, *, severity: PanelSeverity = "info") -> None:
    """Remember the latest N-panel demo action result."""

    global _panel_action_feedback  # noqa: PLW0603 - module-local UI feedback slot.
    cleaned = " ".join(message.split())
    _panel_action_feedback = _PanelActionFeedback(severity=severity, message=cleaned) if cleaned else None


def _current_panel_action_feedback() -> _PanelActionFeedback | None:
    return _panel_action_feedback


def session_summary_from_value(sessions: object | None) -> SessionSummaryLike | None:
    return _session.session_summary_from_value(sessions)


def is_visible_demo_session(session: SessionInfoLike) -> bool:
    return _session.is_visible_demo_session(session)


def visible_demo_window_key_for_session(session: SessionInfoLike) -> str | None:
    return _session.visible_demo_window_key_for_session(session)


def latest_visible_demo_session(
    summary: SessionSummaryLike | None,
    *,
    window_key: str | None = None,
) -> SessionInfoLike | None:
    return _session.latest_visible_demo_session(summary, window_key=window_key)


def _can_attempt_session_from_state(
    *,
    native_bridge_ready: bool,
    runtime_package_ready: bool,
    symbol_ready: bool,
    symbol_preparing: bool,
    sessions: SessionSummaryLike | None,
) -> bool:
    if not native_bridge_ready or not runtime_package_ready or not (symbol_ready or symbol_preparing):
        return False
    if sessions is None:
        return True
    if sessions.max_slots <= 0:
        return True
    return sessions.active_count < sessions.max_slots


def _append_detail(detail: str, item: str) -> str:
    return " ".join(part for part in (detail, item) if part)


_NOT_INSTALLED_STATE = WebUIPanelState(
    web_runtime_available=False,
    status="not_installed",
    severity="warning",
    message="Nexus UI Web is not installed.",
    detail="Install or enable the Web runtime before opening a Nexus UI Web demo.",
    demo_enabled=False,
    primary_action_label=None,
    select_pdb_action_label=None,
    start_helper_action_label=None,
    stop_helper_action_label=None,
    web_runtime_ready=False,
    web_runtime_status="Not Installed",
    web_runtime_detail="",
    native_bridge_ready=False,
    native_bridge_status="Not Installed",
    helper_ready=False,
    helper_status="Not Installed",
    runtime_package_ready=False,
    runtime_package_status="Not Installed",
)


def _runtime_import_failed_state(error: ModuleNotFoundError) -> WebUIPanelState:
    reason = " ".join(str(error).split())
    detail = _i18n.iface("The Web runtime still has an unavailable dependency; the panel is running in safe mode.")
    if reason:
        detail = _i18n.format_iface("{detail} Reason: {reason}", detail=detail, reason=reason)
    return WebUIPanelState(
        web_runtime_available=False,
        status="runtime_unavailable",
        severity="warning",
        message="The Web runtime is not ready.",
        detail=detail,
        demo_enabled=False,
        primary_action_label=None,
        select_pdb_action_label=None,
        start_helper_action_label=None,
        stop_helper_action_label=None,
        web_runtime_ready=False,
        web_runtime_status="Not Ready",
        web_runtime_detail=reason,
        native_bridge_ready=False,
        native_bridge_status="Not Checked",
        helper_ready=False,
        helper_status="Not Started",
        runtime_package_ready=False,
        runtime_package_status="Not Checked",
    )


def get_panel_state() -> WebUIPanelState:
    """Return the user-visible Web runtime capability state."""
    try:
        runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    except ModuleNotFoundError as exc:
        return _runtime_import_failed_state(exc)
    if runtime_adapter is None:
        return _NOT_INSTALLED_STATE

    try:
        availability = runtime_adapter.probe_web_runtime_availability()
    except ModuleNotFoundError as exc:
        return _runtime_import_failed_state(exc)
    return _state_from_availability(availability)


def _state_from_availability(availability: AvailabilityLike) -> WebUIPanelState:
    codes = _blocker_codes(availability)
    action_feedback = _current_panel_action_feedback()
    detail_items = [display_blocker(blocker) for blocker in availability.blockers]
    detail_items.extend(
        str(getattr(item, "message", ""))
        for item in _progress_items(availability)
        if isinstance(getattr(item, "message", None), str)
    )
    detail_items.extend(
        str(getattr(item, "message", ""))
        for item in _diagnostic_items(availability)
        if isinstance(getattr(item, "message", None), str)
    )
    detail = " ".join(item for item in detail_items if item)
    web_runtime_ready, web_runtime_status, web_runtime_detail = _web_runtime_status(availability, codes)
    native_bridge_ready, native_bridge_status = _native_bridge_status(codes)
    symbol_ready, symbol_status, symbol_detail, can_resolve_symbols = _symbol_status(availability, codes)
    helper_ready, helper_status = _helper_status(availability, codes)
    runtime_package_ready, runtime_package_status = _runtime_package_status(availability, codes)
    helper_info = _helper_info(availability)
    package_info = _runtime_package_info(availability)
    if package_info is not None and package_info.status == "available":
        detail = _append_detail(detail, package_info.message)
    if helper_info is not None and helper_info.status == "running":
        helper_process = (
            _i18n.format_iface("Background PID {pid}", pid=helper_info.pid)
            if helper_info.pid is not None
            else _i18n.iface("Background process is running")
        )
        helper_executable = getattr(helper_info, "executable", None)
        if isinstance(helper_executable, str) and helper_executable:
            helper_process = _i18n.format_iface(
                "{status} · Executable {path}",
                status=helper_process,
                path=helper_executable,
            )
        detail = _append_detail(detail, helper_process)
    runtime_info = _runtime_info(availability)
    helper_pool_value = getattr(runtime_info, "helper_pool_status", None) if runtime_info is not None else None
    helper_pool_status = str(helper_pool_value) if helper_pool_value is not None else ""
    sessions = _session._session_summary(availability)
    active_session = _session._latest_active_session(sessions)
    visible_session = latest_visible_demo_session(sessions)
    latest_error_session = _session._latest_visible_demo_error_session(sessions)
    detail = _append_detail(detail, _session._format_latest_session_error(latest_error_session))
    requires_visible_refresh_timer = any(
        session.status in _ACTIVE_SESSION_STATUSES and is_visible_demo_session(session)
        for session in (sessions.sessions if sessions is not None else ())
    )
    session_ready = active_session is not None and active_session.status in _READY_SESSION_STATUSES
    if active_session is not None:
        session_status = _SESSION_STATUS_LABELS.get(active_session.status, active_session.status.replace("_", " "))
        slot_status = _SLOT_STATUS_LABELS.get(active_session.slot.status, active_session.slot.status.replace("_", " "))
        slot_ready = active_session.status in _READY_SESSION_STATUSES and active_session.slot.status == "running"
    elif sessions is not None:
        if latest_error_session is not None:
            session_status = "Error"
            slot_status = _SLOT_STATUS_LABELS.get(
                latest_error_session.slot.status,
                latest_error_session.slot.status.replace("_", " "),
            )
        else:
            session_status = f"0/{sessions.max_slots}"
            slot_status = f"{sessions.occupied_slots}/{sessions.max_slots}"
        slot_ready = False
    else:
        session_status = "Not Ready"
        slot_status = "Not Ready"
        slot_ready = False
    can_start_helper = (
        runtime_package_ready
        and native_bridge_ready
        and symbol_ready
        and (helper_info is None or helper_info.status in {"stopped", "exited", "crashed", "start_failed"})
    )
    can_stop_helper = helper_info is not None and helper_info.status == "running"
    symbol_preparing = _has_symbol_preparation_progress(availability)
    can_attempt_new_session = _can_attempt_session_from_state(
        native_bridge_ready=native_bridge_ready,
        runtime_package_ready=runtime_package_ready,
        symbol_ready=symbol_ready,
        symbol_preparing=symbol_preparing,
        sessions=sessions,
    )
    active_keys = _session._active_demo_keys(sessions)
    can_toggle_any = bool(can_attempt_new_session) or bool(active_keys)
    active_demo_key = _session.demo_catalog_key_for_session(visible_session) if visible_session is not None else None
    active_css_viewport_size = None
    active_draw_size = None
    active_scale_factor = None
    active_session_id = None
    if visible_session is not None:
        active_css_viewport_size = (
            visible_session.css_viewport_size.width,
            visible_session.css_viewport_size.height,
        )
        active_draw_size = (
            visible_session.rect.width,
            visible_session.rect.height,
        )
        active_scale_factor = visible_session.scale_factor
        active_session_id = visible_session.session_id
    # The available/unavailable panels share every field except the readiness
    # flags and action labels: build the unavailable state once, then derive the
    # available one by overriding only the fields that flip when the runtime is
    # ready.
    unavailable_state = WebUIPanelState(
        web_runtime_available=False,
        status=availability.status,
        severity="warning",
        message=display_reason(availability),
        detail=detail,
        demo_enabled=can_toggle_any,
        action_message=None if action_feedback is None else action_feedback.message,
        action_severity="info" if action_feedback is None else action_feedback.severity,
        primary_action_label="Retry",
        select_pdb_action_label=_SELECT_PDB_ACTION_LABEL if can_resolve_symbols else None,
        start_helper_action_label="Start Background Process" if can_start_helper else None,
        stop_helper_action_label="Stop Background Process" if can_stop_helper else None,
        active_demo_keys=active_keys,
        web_runtime_ready=web_runtime_ready,
        web_runtime_status=web_runtime_status,
        web_runtime_detail=web_runtime_detail,
        helper_pool_status=helper_pool_status,
        native_bridge_ready=native_bridge_ready,
        native_bridge_status=native_bridge_status,
        symbol_ready=symbol_ready,
        symbol_status=symbol_status,
        symbol_detail=symbol_detail,
        helper_ready=helper_ready,
        helper_status=helper_status,
        runtime_package_ready=runtime_package_ready,
        runtime_package_status=runtime_package_status,
        runtime_package_notice=_runtime_package_notice(availability, codes),
        session_ready=session_ready,
        session_status=session_status,
        slot_ready=slot_ready,
        slot_status=slot_status,
        requires_visible_refresh_timer=requires_visible_refresh_timer,
        requires_panel_refresh_timer=bool(_progress_items(availability)),
        active_session=visible_session,
        active_demo_key=active_demo_key,
        active_css_viewport_size=active_css_viewport_size,
        active_draw_size=active_draw_size,
        active_scale_factor=active_scale_factor,
        active_visible_surface_session_id=active_session_id,
    )
    if not availability.available:
        return unavailable_state
    return replace(
        unavailable_state,
        web_runtime_available=True,
        severity="info",
        primary_action_label=None,
        web_runtime_ready=True,
        web_runtime_status="Shared",
        native_bridge_ready=True,
        native_bridge_status="Self-check Passed",
        symbol_ready=True,
        runtime_package_ready=True,
        runtime_package_status="Ready",
        runtime_package_notice=None,
    )
