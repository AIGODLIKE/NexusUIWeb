"""Session summary helpers for the local development status panel."""

from __future__ import annotations

from typing import cast

from ...demos import _catalog
from ...i18n import native as _i18n
from ...shared._constants import _ACTIVE_SESSION_STATUSES
from ...shared._panel_state import PanelSessionSummary
from ...shared._web_protocols import AvailabilityLike, SessionInfoLike, SessionSummaryLike
from ._extractors import _session_info

__all__ = (
    "_active_demo_keys",
    "_format_latest_session_error",
    "_latest_active_session",
    "_latest_visible_demo_error_session",
    "_session_summary",
    "demo_catalog_key_for_session",
    "is_visible_demo_session",
    "latest_visible_demo_session",
    "session_summary_from_value",
    "visible_demo_window_key_for_session",
)

_TARGET_WINDOW_KEY_MARKER = "#area-"


def session_summary_from_value(sessions: object | None) -> SessionSummaryLike | None:
    if sessions is None:
        return None
    max_slots = getattr(sessions, "max_slots", None)
    active_count = getattr(sessions, "active_count", None)
    occupied_slots = getattr(sessions, "occupied_slots", None)
    message = getattr(sessions, "message", None)
    session_items_raw: object = getattr(sessions, "sessions", None)
    if not isinstance(session_items_raw, tuple):
        return None
    session_items = cast(tuple[object, ...], session_items_raw)
    valid_items: list[SessionInfoLike] = []
    for item in session_items:
        session = _session_info(item)
        if session is not None:
            valid_items.append(session)
    valid_sessions = tuple(valid_items)
    if (
        isinstance(max_slots, int)
        and isinstance(active_count, int)
        and isinstance(occupied_slots, int)
        and isinstance(message, str)
    ):
        return cast(
            SessionSummaryLike,
            PanelSessionSummary(
                sessions=valid_sessions,
                max_slots=max_slots,
                active_count=active_count,
                occupied_slots=occupied_slots,
                message=message,
            ),
        )
    return None


def _session_summary(availability: AvailabilityLike) -> SessionSummaryLike | None:
    return session_summary_from_value(getattr(availability, "sessions", None))


def _latest_active_session(summary: SessionSummaryLike | None) -> SessionInfoLike | None:
    if summary is None:
        return None
    for session in reversed(summary.sessions):
        if session.status in _ACTIVE_SESSION_STATUSES:
            return session
    return None


def is_visible_demo_session(session: SessionInfoLike) -> bool:
    return demo_catalog_key_for_session(session) is not None


def visible_demo_window_key_for_session(session: SessionInfoLike) -> str | None:
    if demo_catalog_key_for_session(session) is None:
        return None
    return session.window_key


def demo_catalog_key_for_session(session: SessionInfoLike) -> str | None:
    window_key = session.window_key
    if session.plugin_id != _catalog._PANEL_PLUGIN_ID or window_key is None:
        return None
    return _demo_catalog_key_from_window_key(window_key)


def _demo_catalog_key_from_window_key(window_key: str) -> str | None:
    if _catalog_has_window_key(window_key):
        return window_key
    logical_key, marker, _target_suffix = window_key.partition(_TARGET_WINDOW_KEY_MARKER)
    if marker and _catalog_has_window_key(logical_key):
        return logical_key
    return None


def _catalog_has_window_key(window_key: str) -> bool:
    return _catalog.has_entry(window_key)


def _active_demo_keys(summary: SessionSummaryLike | None) -> tuple[str, ...]:
    if summary is None:
        return ()
    active: list[str] = []
    for session in summary.sessions:
        if session.status not in _ACTIVE_SESSION_STATUSES:
            continue
        if not is_visible_demo_session(session):
            continue
        window_key = demo_catalog_key_for_session(session)
        if window_key is not None and window_key not in active:
            active.append(window_key)
    return tuple(active)


def latest_visible_demo_session(
    summary: SessionSummaryLike | None,
    *,
    window_key: str | None = None,
) -> SessionInfoLike | None:
    if summary is None:
        return None
    if window_key is not None and not _catalog_has_window_key(window_key):
        return None
    for session in reversed(summary.sessions):
        if session.status not in _ACTIVE_SESSION_STATUSES:
            continue
        if not is_visible_demo_session(session):
            continue
        if window_key is not None and demo_catalog_key_for_session(session) != window_key:
            continue
        return session
    return None


def _latest_visible_demo_error_session(summary: SessionSummaryLike | None) -> SessionInfoLike | None:
    if summary is None:
        return None
    for session in reversed(summary.sessions):
        if not is_visible_demo_session(session):
            continue
        if session.status == "error":
            return session
        return None
    return None


def _format_latest_session_error(session: SessionInfoLike | None) -> str:
    if session is None:
        return ""
    error_code = getattr(session, "error_code", None)
    if isinstance(error_code, str) and error_code:
        return _i18n.format_iface(
            "Latest window failure: {error_code} · {message}",
            error_code=error_code,
            message=session.message,
        )
    return _i18n.format_iface("Latest window failure: {message}", message=session.message)
