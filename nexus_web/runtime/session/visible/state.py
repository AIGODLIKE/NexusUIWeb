"""Visible Web session membership."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ....cef.args import HelperSurfaceLaunch
from ....contracts.availability import WebHelperStatus
from ....contracts.platform import is_macos
from ....contracts.session import WebSessionInfo, WebSessionStatus
from ....contracts.types import WebSurfaceScreenGeometry
from ...geometry import WebSessionGeometry
from ...helper.ports import HelperSurfacePort


def _new_session_id_set() -> set[str]:
    return set()


@dataclass(slots=True)
class PendingVisibleResize:
    sent: WebSessionGeometry
    target: WebSessionGeometry
    surface: HelperSurfaceLaunch
    web_root: Path
    on_applied: Callable[[WebSessionInfo], None]
    on_target_applied: Callable[[WebSessionInfo], None]
    acknowledged: bool = False


@dataclass(slots=True)
class VisibleSessionState:
    """Own the active visible-session index."""

    _session_ids: set[str] = field(default_factory=_new_session_id_set)
    _resize_screen_geometry: dict[str, WebSurfaceScreenGeometry | None] = field(
        default_factory=dict[str, WebSurfaceScreenGeometry | None]
    )

    pending_resizes: dict[str, PendingVisibleResize] = field(default_factory=dict[str, PendingVisibleResize])

    def add(self, session_id: str) -> None:
        self._session_ids.add(session_id)

    def remove(self, session_id: str) -> None:
        self._session_ids.discard(session_id)
        self._resize_screen_geometry.pop(session_id, None)
        self.pending_resizes.pop(session_id, None)

    def contains(self, session_id: str) -> bool:
        return session_id in self._session_ids

    def is_empty(self) -> bool:
        return not self._session_ids

    def snapshot(self) -> tuple[str, ...]:
        # sorted() pins a deterministic order at the point the unordered set
        # leaves the store, so multi-window draw and teardown iterate the same
        # way across processes and hash seeds. Set iteration order is
        # intentionally unstable (PYTHONHASHSEED), and callers have no per-call
        # ordering of their own; session ids are plain strings, so lexical sort
        # is stable and locale-free.
        return tuple(sorted(self._session_ids))

    def begin_geometry_update(self, session_id: str, *, wait_for_screen_geometry: bool = False) -> None:
        if wait_for_screen_geometry or is_macos():
            self._resize_screen_geometry[session_id] = None

    def defer_screen_geometry(self, session: WebSessionInfo, geometry: WebSurfaceScreenGeometry) -> bool:
        session_id = session.session_id
        if session_id not in self._resize_screen_geometry:
            return session_id in self.pending_resizes
        # The control dispatcher assigns the wire sequence at send time.
        if _screen_geometry_matches(session, geometry):
            self._resize_screen_geometry[session_id] = geometry
        return True

    def flush_screen_geometry(
        self,
        get_session: Callable[[str], WebSessionInfo | None],
        get_helper: Callable[[str], HelperSurfacePort],
        on_failure: Callable[[tuple[str, ...], str], None],
    ) -> None:
        # CEF can lose the pending resize surface when a screen notification
        # invalidates it before the resized frame has arrived.
        for session_id, geometry in tuple(self._resize_screen_geometry.items()):
            session = get_session(session_id)
            if session is None or session.status != WebSessionStatus.RUNNING or session_id in self.pending_resizes:
                continue
            self._resize_screen_geometry.pop(session_id)
            if geometry is None or not _screen_geometry_matches(session, geometry):
                continue
            result = get_helper(session_id).update_surface_geometry(session.surface_id, geometry)
            if result.status != WebHelperStatus.RUNNING:
                on_failure((session_id,), result.message)


def _screen_geometry_matches(session: WebSessionInfo, geometry: WebSurfaceScreenGeometry) -> bool:
    return (
        geometry.view_width_dip == session.css_viewport_size.width
        and geometry.view_height_dip == session.css_viewport_size.height
        and abs(geometry.scale_factor - session.scale_factor) <= 0.001
    )


__all__ = ["VisibleSessionState"]
