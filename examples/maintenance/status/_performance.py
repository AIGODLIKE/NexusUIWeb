"""Runtime diagnostics aggregation for the Nexus UI Web demo panel."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import cast

from ...shared import _surface_adapter
from ...shared._constants import _PERFORMANCE_DISPLAY_INTERVAL_SECONDS
from ...shared._panel_state import PanelPerformanceSnapshot, WebUIPanelState
from ...shared._web_protocols import (
    SurfaceDrawDiagnosticsSnapshotLike,
    SurfaceDrawSessionDiagnosticsLike,
)


@dataclass(slots=True)
class _DisplayFpsLatch:
    source_id: str | None = None
    value: float | None = None
    updated_at: float | None = None

    def reset(self) -> None:
        self.source_id = None
        self.value = None
        self.updated_at = None

    def display(self, source_id: str | None, fps: float | None, *, now: float) -> float | None:
        if source_id is None or fps is None:
            self.reset()
            return None
        if self.source_id != source_id or self.updated_at is None:
            self.source_id = source_id
            self.value = fps
            self.updated_at = now
            return fps
        if now - self.updated_at >= _PERFORMANCE_DISPLAY_INTERVAL_SECONDS:
            self.value = fps
            self.updated_at = now
        return self.value


_draw_fps_latch = _DisplayFpsLatch()
_cef_fps_latch = _DisplayFpsLatch()
_NOISY_FAILURE_CATEGORIES = frozenset(
    {
        "first_frame_pending",
        "frame_file_unavailable",
    }
)
_FAILURE_LABELS: dict[str, str] = {
    "texture_format_unsupported": "Unsupported Texture Format",
    "gpu_copy_failed": "GPU Copy Failed",
    "gpu_import_failed": "GPU Import Failed",
    "stale_bridge_symbols": "Stale Bridge Symbols",
    "unknown_draw_failure": "Native Draw Failed",
}
_UNKNOWN_FAILURE_LABEL = "Native Draw Failed"


def reset_draw() -> None:
    _draw_fps_latch.reset()
    _cef_fps_latch.reset()


def _select_surface_session(
    diagnostics: SurfaceDrawDiagnosticsSnapshotLike,
    *,
    session_id: str | None,
) -> SurfaceDrawSessionDiagnosticsLike | None:
    if session_id is None:
        return None
    for session in diagnostics.sessions:
        if session.session_id == session_id:
            return session
    return None


def _surface_draw_diagnostics() -> SurfaceDrawDiagnosticsSnapshotLike | None:
    try:
        runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    except ModuleNotFoundError:
        return None
    if runtime_adapter is None:
        return None
    get_draw_diagnostics = getattr(runtime_adapter, "get_draw_diagnostics", None)
    if not callable(get_draw_diagnostics):
        return None
    return cast(SurfaceDrawDiagnosticsSnapshotLike, get_draw_diagnostics())


def _active_session_id(state: WebUIPanelState) -> str | None:
    return state.active_visible_surface_session_id


def _latest_web_error() -> str | None:
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return None
    return runtime_adapter.get_latest_web_error()


def _format_last_failure(session: SurfaceDrawSessionDiagnosticsLike | None) -> str | None:
    if session is None:
        return None
    message = getattr(session, "last_failure_message", None)
    if message is None:
        return None
    category = getattr(session, "last_failure_category", None)
    if category in _NOISY_FAILURE_CATEGORIES:
        return None
    if isinstance(category, str):
        return _FAILURE_LABELS.get(category, _UNKNOWN_FAILURE_LABEL)
    return _UNKNOWN_FAILURE_LABEL


def snapshot(state: WebUIPanelState) -> PanelPerformanceSnapshot:
    now = time.monotonic()
    surface_session = None
    surface_diagnostics = _surface_draw_diagnostics()
    if surface_diagnostics is not None:
        surface_session = _select_surface_session(
            surface_diagnostics,
            session_id=_active_session_id(state),
        )
    draw_source_id = None if surface_session is None else surface_session.session_id
    return PanelPerformanceSnapshot(
        draw_fps=_draw_fps_latch.display(
            draw_source_id,
            None if surface_session is None else surface_session.fps,
            now=now,
        ),
        cef_fps=_cef_fps_latch.display(
            draw_source_id,
            None if surface_session is None else surface_session.fresh_frame_fps,
            now=now,
        ),
        surface_size=None if surface_session is None else surface_session.last_surface_size,
        texture_size=None if surface_session is None else surface_session.last_texture_size,
        draw_rect=None if surface_session is None else surface_session.last_draw_rect,
        viewport=None if surface_session is None else surface_session.last_viewport,
        last_failure=_format_last_failure(surface_session),
        last_error=_latest_web_error(),
    )
