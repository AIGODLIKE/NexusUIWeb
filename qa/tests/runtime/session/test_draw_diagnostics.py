from __future__ import annotations

from dataclasses import replace

from nexus_web.contracts.session import WebFrameDrawResult
from nexus_web.runtime.session.surface.diagnostics import WebDrawDiagnosticsStore
from qa.tests.runtime._runtime_fixtures import _draw_result


def _draw_failure_result() -> WebFrameDrawResult:
    base: WebFrameDrawResult = _draw_result()
    return replace(
        base,
        ok=False,
        status=1,
        receive_status=0,
        import_status=3,
        draw_status=1,
        message="import failed",
    )


def _fps_for_interval(*, interval_ms: float, display_refresh_hz: float | None) -> float | None:
    store = WebDrawDiagnosticsStore()
    store.record_session_draw_result(
        "session",
        _draw_result(),
        now=0.0,
        display_refresh_hz=display_refresh_hz,
    )
    store.record_session_draw_result(
        "session",
        _draw_result(),
        now=interval_ms / 1000.0,
        display_refresh_hz=display_refresh_hz,
    )
    snapshot = store.snapshot(now=interval_ms / 1000.0)
    return snapshot.sessions[0].fps


def test_draw_diagnostics_caps_fps_by_display_refresh() -> None:
    assert _fps_for_interval(interval_ms=5.0, display_refresh_hz=60.0) == 60.0


def test_draw_diagnostics_caps_fps_by_diagnostic_ceiling_for_high_refresh_display() -> None:
    assert _fps_for_interval(interval_ms=5.0, display_refresh_hz=165.0) == 144.0


def test_draw_diagnostics_caps_fps_by_diagnostic_ceiling_when_refresh_is_unknown() -> None:
    assert _fps_for_interval(interval_ms=5.0, display_refresh_hz=None) == 144.0


def test_draw_diagnostics_clears_recent_failure_after_success() -> None:
    store = WebDrawDiagnosticsStore()
    store.record_session_draw_result("session", _draw_failure_result(), now=0.0)

    failed_snapshot = store.snapshot(now=0.0)
    assert failed_snapshot.sessions[0].last_failure_message == "import failed"
    assert failed_snapshot.sessions[0].last_failure_category == "gpu_import_failed"

    store.record_session_draw_result("session", _draw_result(), now=0.1)

    recovered_snapshot = store.snapshot(now=0.1)
    assert recovered_snapshot.sessions[0].last_failure_message is None
    assert recovered_snapshot.sessions[0].last_failure_category is None


def test_draw_diagnostics_distinguishes_host_draws_from_fresh_frames() -> None:
    store = WebDrawDiagnosticsStore()
    first = replace(
        _draw_result(),
        fresh_frame=True,
        frame_sequence=10,
        paint_count=12,
        queue_depth_at_start=1,
        received_frame_count=1,
    )
    latest = replace(
        _draw_result(),
        fresh_frame=True,
        frame_sequence=13,
        paint_count=15,
        queue_depth_at_start=3,
        received_frame_count=3,
    )
    store.record_session_draw_result(
        "session",
        first,
        now=0.0,
        display_refresh_hz=120.0,
        cef_target_fps=60,
    )
    store.record_session_draw_result(
        "session",
        latest,
        now=0.01,
        display_refresh_hz=120.0,
        cef_target_fps=60,
    )

    diagnostics = store.snapshot(now=0.01).sessions[0]
    assert diagnostics.frame_count == 2
    assert diagnostics.fresh_frame_count == 2
    assert diagnostics.fresh_frame_fps == 60.0
    assert diagnostics.sequence_gap_count == 2
    assert diagnostics.coalesced_frame_count == 2
    assert diagnostics.last_frame_sequence == 13
    assert diagnostics.last_queue_depth_at_start == 3
