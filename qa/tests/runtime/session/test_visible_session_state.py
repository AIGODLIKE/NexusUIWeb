from __future__ import annotations

import pytest

from nexus_web.runtime.session.visible.state import VisibleSessionState


def test_snapshot_returns_sorted_order_regardless_of_insertion() -> None:
    state = VisibleSessionState()
    # Spread-out, non-monotonic words: their set iteration order is very unlikely
    # to coincide with lexical order, so a regression to tuple(set(...)) would
    # surface here rather than passing by hash-seed luck.
    inserted = ("zeta", "alpha", "mike", "bravo", "yankee", "charlie", "november")
    for session_id in inserted:
        state.add(session_id)
    assert state.snapshot() == ("alpha", "bravo", "charlie", "mike", "november", "yankee", "zeta")


def test_snapshot_is_deterministic_for_reversed_insertion() -> None:
    forward = VisibleSessionState()
    reverse = VisibleSessionState()
    ids = ("mike", "alpha", "zeta")
    for session_id in ids:
        forward.add(session_id)
    for session_id in reversed(ids):
        reverse.add(session_id)
    # Assert the explicit sorted sequence (not just forward == reverse, which a
    # set-based impl would also satisfy since the element sets are identical).
    assert forward.snapshot() == reverse.snapshot() == ("alpha", "mike", "zeta")


def test_add_is_idempotent() -> None:
    state = VisibleSessionState()
    state.add("session")
    state.add("session")
    assert state.snapshot() == ("session",)
    assert state.contains("session")


def test_remove_missing_session_is_idempotent() -> None:
    state = VisibleSessionState()
    state.add("present")
    state.remove("absent")
    state.remove("present")
    state.remove("present")
    assert state.is_empty()
    assert state.snapshot() == ()


def test_snapshot_does_not_track_later_mutations() -> None:
    state = VisibleSessionState()
    state.add("a")
    first = state.snapshot()
    state.add("b")
    assert first == ("a",)
    assert state.snapshot() == ("a", "b")


@pytest.mark.parametrize("is_mac", [True, False])
def test_screen_geometry_waits_for_resized_frame_and_uses_latest_position(
    monkeypatch: pytest.MonkeyPatch, is_mac: bool
) -> None:
    from dataclasses import replace
    from typing import cast

    from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
    from nexus_web.contracts.session import WebSessionRequest, WebSessionStatus
    from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
    from nexus_web.contracts.types import WebSurfaceScreenGeometry
    from nexus_web.runtime.helper.ports import HelperSurfacePort
    from nexus_web.runtime.session.state.store import WebSessionStore
    from nexus_web.runtime.session.visible import state as visible_state_module
    from qa.tests.runtime.session.test_visible_surface_lifecycle import _helper

    monkeypatch.setattr(visible_state_module, "is_macos", lambda: is_mac)
    state = VisibleSessionState()
    session = WebSessionStore().create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.resize",
            client_key="client.resize",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    waiting = replace(session, status=WebSessionStatus.WAITING_FIRST_FRAME)
    ready = replace(session, status=WebSessionStatus.RUNNING)
    w, h = session.css_viewport_size.width, session.css_viewport_size.height
    first = WebSurfaceScreenGeometry(1, 10, 20, 10 + w, 20 + h, w, h, session.scale_factor)
    latest = replace(first, screen_left_px=15, screen_right_px=15 + w)
    stale = replace(first, geometry_sequence=3, view_width_dip=w + 1)
    calls: list[WebSurfaceScreenGeometry] = []

    class Helper:
        def update_surface_geometry(self, surface_id: str, geometry: WebSurfaceScreenGeometry) -> WebHelperProcessInfo:
            assert surface_id == session.surface_id
            calls.append(geometry)
            return _helper(WebHelperStatus.RUNNING)

    def failed(ids: tuple[str, ...], message: str) -> None:
        pytest.fail(f"Unexpected screen geometry failure {ids}: {message}")

    helper = cast(HelperSurfacePort, Helper())
    state.add(session.session_id)
    state.begin_geometry_update(session.session_id, wait_for_screen_geometry=not is_mac)
    assert state.defer_screen_geometry(waiting, first)
    assert state.defer_screen_geometry(waiting, latest)
    assert state.defer_screen_geometry(waiting, stale)
    state.flush_screen_geometry(lambda _id: waiting, lambda _id: helper, failed)
    assert calls == []
    state.flush_screen_geometry(lambda _id: ready, lambda _id: helper, failed)
    assert calls == [latest]
    state.begin_geometry_update(session.session_id, wait_for_screen_geometry=not is_mac)
    assert state.defer_screen_geometry(waiting, first)
    after_frame = replace(latest, screen_top_px=25, screen_bottom_px=25 + h)
    assert state.defer_screen_geometry(ready, after_frame)
    state.flush_screen_geometry(lambda _id: ready, lambda _id: helper, failed)
    assert calls == [latest, after_frame]
    state.begin_geometry_update(session.session_id, wait_for_screen_geometry=not is_mac)
    assert state.defer_screen_geometry(waiting, first)
    state.remove(session.session_id)
    state.flush_screen_geometry(lambda _id: ready, lambda _id: helper, failed)
    assert calls == [latest, after_frame]


def test_sync_visible_session_surface_geometry_deduplicates_unchanged_geometry() -> None:
    from dataclasses import replace
    from typing import cast

    from nexus_web.contracts.availability import WebHelperProcessInfo, WebHelperStatus
    from nexus_web.contracts.session import WebSessionInfo, WebSessionRequest, WebSessionStatus
    from nexus_web.contracts.source import WebSourceInfo, WebSourceKind
    from nexus_web.contracts.types import WebSurfaceScreenGeometry
    from nexus_web.runtime.helper.ports import HelperSurfacePort
    from nexus_web.runtime.session.state.store import WebSessionStore
    from nexus_web.runtime.session.visible.geometry_sync import (
        VisibleSurfaceGeometrySessionProvider,
        sync_visible_session_surface_geometry,
    )
    from qa.tests.runtime.session.test_visible_surface_lifecycle import _helper

    state = VisibleSessionState()
    base = WebSessionStore().create_waiting_session(
        WebSessionRequest(
            plugin_id="plugin.geom",
            client_key="client.geom",
            source=WebSourceInfo(kind=WebSourceKind.LOCAL_PLUGIN, value="file:///tmp/index.html"),
        )
    )
    current_session = replace(base, status=WebSessionStatus.RUNNING, connection_epoch=1)
    state.add(current_session.session_id)
    calls: list[WebSurfaceScreenGeometry] = []
    next_status = [WebHelperStatus.RUNNING]

    class Helper:
        def describe(self) -> WebHelperProcessInfo:
            return _helper(WebHelperStatus.RUNNING)

        def update_surface_geometry(self, surface_id: str, geometry: WebSurfaceScreenGeometry) -> WebHelperProcessInfo:
            assert surface_id == current_session.surface_id
            calls.append(geometry)
            return _helper(next_status[0])

    helper = cast(HelperSurfacePort, Helper())

    class Lifecycle:
        def require_visible_session(self, session_id: str, *, label: str) -> WebSessionInfo:
            del label
            assert session_id == current_session.session_id
            return current_session

        def helper_for_session(self, session_id: str) -> HelperSurfacePort:
            assert session_id == current_session.session_id
            return helper

    provider = cast(VisibleSurfaceGeometrySessionProvider, Lifecycle())
    w, h = current_session.css_viewport_size.width, current_session.css_viewport_size.height
    g1 = WebSurfaceScreenGeometry(1, 10, 20, 10 + w, 20 + h, w, h, current_session.scale_factor)
    g1_new_seq = replace(g1, geometry_sequence=2)
    g2_moved = replace(g1, geometry_sequence=3, screen_left_px=15, screen_right_px=15 + w)

    # First call sends; identical geometry with a bumped sequence is skipped.
    assert (
        sync_visible_session_surface_geometry(provider, current_session.session_id, g1, state=state).status
        == WebHelperStatus.RUNNING
    )
    assert (
        sync_visible_session_surface_geometry(provider, current_session.session_id, g1_new_seq, state=state).status
        == WebHelperStatus.RUNNING
    )
    assert calls == [g1]

    # Changed coordinates send and update the cached signature.
    sync_visible_session_surface_geometry(provider, current_session.session_id, g2_moved, state=state)
    sync_visible_session_surface_geometry(
        provider, current_session.session_id, replace(g2_moved, geometry_sequence=4), state=state
    )
    assert calls == [g1, g2_moved]

    # Connection epoch change invalidates the cached signature and sends again.
    current_session = replace(current_session, connection_epoch=2)
    sync_visible_session_surface_geometry(provider, current_session.session_id, g2_moved, state=state)
    assert calls == [g1, g2_moved, g2_moved]

    # Explicit forget / remove clears the cache so the next identical call sends.
    state.forget_screen_geometry(current_session.session_id)
    sync_visible_session_surface_geometry(provider, current_session.session_id, g2_moved, state=state)
    assert len(calls) == 4

    state.remove(current_session.session_id)
    state.add(current_session.session_id)
    sync_visible_session_surface_geometry(provider, current_session.session_id, g2_moved, state=state)
    assert len(calls) == 5

    # Failed update does not poison the cache.
    g3_moved = replace(g2_moved, geometry_sequence=5, screen_top_px=30, screen_bottom_px=30 + h)
    next_status[0] = WebHelperStatus.START_FAILED
    assert (
        sync_visible_session_surface_geometry(provider, current_session.session_id, g3_moved, state=state).status
        == WebHelperStatus.START_FAILED
    )
    next_status[0] = WebHelperStatus.RUNNING
    assert (
        sync_visible_session_surface_geometry(provider, current_session.session_id, g3_moved, state=state).status
        == WebHelperStatus.RUNNING
    )
    assert len(calls) == 7
