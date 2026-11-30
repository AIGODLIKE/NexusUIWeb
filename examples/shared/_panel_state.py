"""Panel state models for the examples panel."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, TypeAlias

from ._web_protocols import SessionInfoLike

__all__ = (
    "PanelNotice",
    "PanelPerformanceSnapshot",
    "PanelSessionSummary",
    "PanelSeverity",
    "WebUIPanelState",
)

PanelSeverity: TypeAlias = Literal["info", "warning", "error"]


@dataclass(frozen=True, slots=True)
class PanelNotice:
    severity: PanelSeverity
    title: str
    lines: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PanelSessionSummary:
    sessions: tuple[SessionInfoLike, ...]
    max_slots: int
    active_count: int
    occupied_slots: int
    message: str


@dataclass(frozen=True, slots=True)
class PanelPerformanceSnapshot:
    draw_fps: float | None
    cef_fps: float | None
    surface_size: tuple[int, int] | None = None
    texture_size: tuple[int, int] | None = None
    draw_rect: tuple[int, int, int, int] | None = None
    viewport: tuple[int, int, int, int] | None = None
    last_failure: str | None = None
    last_error: str | None = None


@dataclass(frozen=True, slots=True)
class WebUIPanelState:
    """Current panel availability state.

    The demo catalog entries live in :data:`examples.demos._catalog.WEBUI_DEMO_CATALOG`;
    this state model only carries the per-entry activation data and the
    single ``active_session`` record the rendering layer uses for the
    geometry diagnostics box.
    """

    web_runtime_available: bool
    status: str
    severity: PanelSeverity
    message: str
    detail: str
    demo_enabled: bool
    primary_action_label: str | None
    action_message: str | None = None
    action_severity: PanelSeverity = "info"
    select_pdb_action_label: str | None = None
    clear_pdb_action_label: str | None = None
    start_helper_action_label: str | None = None
    stop_helper_action_label: str | None = None
    resolve_symbols_action_label: str | None = None
    web_runtime_ready: bool = False
    web_runtime_status: str = "Not Created"
    web_runtime_detail: str = ""
    helper_pool_status: str = ""
    native_bridge_ready: bool = False
    native_bridge_status: str = "Waiting for Self-check"
    symbol_ready: bool = False
    symbol_status: str = "Waiting for Check"
    symbol_detail: str = ""
    helper_ready: bool = False
    helper_status: str = "Not Started"
    runtime_package_ready: bool = False
    runtime_package_status: str = "Waiting for Check"
    runtime_package_notice: PanelNotice | None = None
    session_ready: bool = False
    session_status: str = "No Session"
    slot_ready: bool = False
    slot_status: str = "Unused"
    active_demo_keys: tuple[str, ...] = ()
    requires_visible_refresh_timer: bool = False
    requires_panel_refresh_timer: bool = False
    active_session: object | None = None
    active_demo_key: str | None = None
    active_css_viewport_size: tuple[int, int] | None = None
    active_draw_size: tuple[int, int] | None = None
    active_scale_factor: float | None = None
    active_visible_surface_session_id: str | None = None
