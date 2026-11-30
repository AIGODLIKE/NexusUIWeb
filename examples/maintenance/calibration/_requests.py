"""Position requests for Nexus UI Web demo windows."""

from __future__ import annotations

from ...shared._constants import _ACTIVE_SESSION_STATUSES
from ...shared._web_protocols import WebRuntimePanelAdapterLike


def set_visible_session_position(
    runtime_adapter: WebRuntimePanelAdapterLike, session_id: str, *, x: int, y: int
) -> bool:
    """Move using the host's current geometry; never recalculate the display scale."""

    try:
        result = runtime_adapter.set_visible_session_position(session_id, x=x, y=y)
    except RuntimeError:
        return False
    return result.status in _ACTIVE_SESSION_STATUSES and result.rect.x == x and result.rect.y == y
