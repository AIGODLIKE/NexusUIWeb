from __future__ import annotations

from nexus_web.contracts.session import WebSessionInfo
from nexus_web.runtime.session.host_port import (
    WebSessionResourceCompletionDrainResult,
    WebSessionResourceCompletionGateway,
)


class FakeWebSessionHostPort:
    """Neutral Host port for runtime tests that do not exercise Blender wiring."""

    def current_window_matches(self, *, session: WebSessionInfo, window_key: str) -> bool:
        del session, window_key
        return False

    def close_current_window(
        self,
        *,
        plugin_id: str,
        client_key: str,
        window_key: str,
        reason: str,
    ) -> bool:
        del plugin_id, client_key, window_key, reason
        return False

    def request_animation_redraw_lease(
        self,
        *,
        session_id: str,
        ttl_seconds: float,
        fps: float,
        now: float,
    ) -> None:
        del session_id, ttl_seconds, fps, now
        return None

    def clear_animation_redraw_lease(self, *, session_id: str) -> None:
        del session_id

    def flush_buffered_external_files(self, *, session: WebSessionInfo) -> int:
        del session
        return 0

    def discard_resource_io_session_state(self, *, session: WebSessionInfo) -> None:
        del session

    def drain_resource_io_completions(
        self,
        *,
        session: WebSessionInfo,
        gateway: WebSessionResourceCompletionGateway,
    ) -> WebSessionResourceCompletionDrainResult:
        del session, gateway
        return WebSessionResourceCompletionDrainResult(
            delivered=0,
            write_failures=0,
            failures=(),
        )


__all__ = ["FakeWebSessionHostPort"]
