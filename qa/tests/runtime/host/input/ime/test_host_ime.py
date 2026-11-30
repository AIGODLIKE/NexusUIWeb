from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

import nexus_web.backend as backend_module
from nexus_web import web
from nexus_web.backend.viewport.area import AreaRegionSnapshot
from nexus_web.contracts.types import WebSurfaceScreenGeometry
from nexus_web.contracts.window import (
    WebBackingPixelSize,
    WebViewportSize,
    WebWindowRect,
    WebWindowSpec,
)
from nexus_web.host import (
    WebHostAreaKey,
    WebHostPointerState,
    WebWindowRegistry,
    plan_web_window_session,
    refresh_web_host_ime_candidate_rect,
    set_web_host_ime_composition,
)
from nexus_web.runtime.input.ime.commands import (
    WebIMEInputKind,
    WebIMEViewportRect,
    WebIMEViewportRectSource,
)
from qa.tests.runtime.host._host_fakes import (
    _FakeLoopRuntime,
    _require_candidate,
    _session_from_request,
)


@pytest.mark.parametrize(
    ("text", "selection_from", "selection_to", "native_from", "native_to"),
    (
        ("拼音", 2, 2, 2, 2),
        ("😀a", 2, 2, 3, 3),
        ("a𠀀b", 1, 2, 1, 3),
        ("a😀𠀀b", 3, 1, 5, 1),
        ("😀a", -1, 99, 0, 3),
    ),
)
def test_web_host_ime_forwards_composition_and_maps_candidate_rect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    selection_from: int,
    selection_to: int,
    native_from: int,
    native_to: int,
) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="ime",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((200, 100))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    # Production keeps session.css_viewport_size == record.viewport (the host
    # syncs them), so the candidate-rect scale derives from one geometry source.
    # Mirror that invariant in the fake to match _candidate_rect_from_viewport.
    registry.register(replace(plan.record, viewport=WebViewportSize(width=100, height=50)))
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="ime",
        session_id="session-ime",
        surface_id="surface-session-ime",
    )
    rect = WebWindowRect(x=20, y=30, width=200, height=100)
    registry.update_geometry(
        plugin_id="plugin.host",
        window_key="ime",
        rect=rect,
        viewport=WebViewportSize(width=100, height=50),
        pixel_size=WebBackingPixelSize(width=200, height=100),
        scale_factor=2.0,
    )
    registry.focus(plugin_id="plugin.host", window_key="ime")
    session = replace(
        _session_from_request(plan.session_request, session_id="session-ime"),
        rect=rect,
        css_viewport_size=WebViewportSize(width=100, height=50),
        pixel_size=WebBackingPixelSize(width=200, height=100),
        scale_factor=2.0,
    )
    runtime = _FakeLoopRuntime((session,))
    runtime.ime_rects["session-ime"] = WebIMEViewportRect(
        sequence=4,
        x=1.0,
        y=1.0,
        width=1.0,
        height=1.0,
        surface_id="surface-session-ime",
    )
    composition_rect = WebIMEViewportRect(
        sequence=5,
        x=25.0,
        y=10.0,
        width=2.0,
        height=6.0,
        surface_id="surface-session-ime",
        source=WebIMEViewportRectSource.COMPOSITION,
    )
    state = WebHostPointerState(
        focused_session_id="session-ime",
        focused_window_key=("plugin.host", "ime"),
    )

    def current_window_region_rect_for_area(**_kwargs: object) -> AreaRegionSnapshot:
        return AreaRegionSnapshot(region_type="WINDOW", x=11, y=17, width=800, height=600)

    def helper_surface_geometry_for_record(_record: object) -> WebSurfaceScreenGeometry:
        return WebSurfaceScreenGeometry(
            geometry_sequence=1,
            screen_left_px=31,
            screen_top_px=41,
            screen_right_px=431,
            screen_bottom_px=241,
            view_width_dip=200,
            view_height_dip=100,
            scale_factor=2.0,
        )

    monkeypatch.setattr(backend_module, "current_window_region_rect_for_area", current_window_region_rect_for_area)
    monkeypatch.setattr(
        "nexus_web.host.window.surface_geometry.sync.helper_surface_geometry_for_record",
        helper_surface_geometry_for_record,
    )

    result = set_web_host_ime_composition(
        text,
        selection_from=selection_from,
        selection_to=selection_to,
        registry=registry,
        runtime=runtime,
        state=state,
    )

    assert result.consumed is True
    assert result.passed_through is False
    assert result.candidate_rect is None
    assert runtime.ime_probe_calls == []
    assert len(runtime.surface_geometry_updates) == 1
    assert runtime.surface_geometry_updates[0][0] == "session-ime"
    assert runtime.surface_geometry_updates[0][1].screen_left_px == 31
    assert len(runtime.ime_commands) == 1
    session_id, command = runtime.ime_commands[0]
    assert session_id == "session-ime"
    assert command.kind == WebIMEInputKind.SET_COMPOSITION
    assert command.text == text
    assert command.selection_from == native_from
    assert command.selection_to == native_to

    runtime.ime_rects["session-ime"] = composition_rect
    runtime.ime_rects_by_source[("session-ime", WebIMEViewportRectSource.COMPOSITION)] = composition_rect
    refreshed = refresh_web_host_ime_candidate_rect(
        registry=registry,
        runtime=runtime,
        state=state,
        request_probe=False,
        source_preference=(WebIMEViewportRectSource.COMPOSITION, WebIMEViewportRectSource.LEGACY),
    )
    candidate = _require_candidate(refreshed.candidate_rect)
    assert candidate.plugin_id == "plugin.host"
    assert candidate.window_key == "ime"
    assert candidate.area_key == area_key
    assert candidate.x == 70.0
    assert candidate.y == 98.0
    assert candidate.width == 4.0
    assert candidate.height == 12.0
    assert candidate.region_x == 11
    assert candidate.region_y == 17
    assert candidate.surface_x == 20.0
    assert candidate.surface_y == 30.0
    assert candidate.surface_width == 200.0
    assert candidate.surface_height == 100.0
    assert candidate.viewport_rect.sequence == 5
    assert len(runtime.surface_geometry_updates) == 2
    assert state.ime_session_id == "session-ime"
    assert state.ime_window_key == ("plugin.host", "ime")
    assert state.ime_rect_min_sequence is None


def test_web_host_ime_composition_rect_ignores_late_probe_rect(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="ime-source",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((200, 100))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(replace(plan.record, viewport=WebViewportSize(width=100, height=50)))
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="ime-source",
        session_id="session-ime-source",
        surface_id="surface-session-ime-source",
    )
    rect = WebWindowRect(x=20, y=30, width=200, height=100)
    registry.update_geometry(
        plugin_id="plugin.host",
        window_key="ime-source",
        rect=rect,
        viewport=WebViewportSize(width=100, height=50),
        pixel_size=WebBackingPixelSize(width=200, height=100),
        scale_factor=2.0,
    )
    registry.focus(plugin_id="plugin.host", window_key="ime-source")
    session = replace(
        _session_from_request(plan.session_request, session_id="session-ime-source"),
        rect=rect,
        css_viewport_size=WebViewportSize(width=100, height=50),
        pixel_size=WebBackingPixelSize(width=200, height=100),
        scale_factor=2.0,
    )
    runtime = _FakeLoopRuntime((session,))
    composition_rect = WebIMEViewportRect(
        sequence=10,
        x=25.0,
        y=10.0,
        width=2.0,
        height=6.0,
        surface_id="surface-session-ime-source",
        source=WebIMEViewportRectSource.COMPOSITION,
    )
    probe_rect = WebIMEViewportRect(
        sequence=11,
        x=80.0,
        y=10.0,
        width=2.0,
        height=6.0,
        surface_id="surface-session-ime-source",
        source=WebIMEViewportRectSource.PROBE,
    )
    runtime.ime_rects["session-ime-source"] = probe_rect
    runtime.ime_rects_by_source[("session-ime-source", WebIMEViewportRectSource.COMPOSITION)] = composition_rect
    runtime.ime_rects_by_source[("session-ime-source", WebIMEViewportRectSource.PROBE)] = probe_rect
    state = WebHostPointerState(
        focused_session_id="session-ime-source",
        focused_window_key=("plugin.host", "ime-source"),
        ime_session_id="session-ime-source",
        ime_window_key=("plugin.host", "ime-source"),
    )

    refreshed = refresh_web_host_ime_candidate_rect(
        registry=registry,
        runtime=runtime,
        state=state,
        request_probe=False,
        source_preference=(WebIMEViewportRectSource.COMPOSITION, WebIMEViewportRectSource.LEGACY),
    )

    candidate = _require_candidate(refreshed.candidate_rect)
    assert candidate.viewport_rect.source is WebIMEViewportRectSource.COMPOSITION
    assert candidate.x == 70.0


def test_web_host_ime_probe_seed_preserves_composition_sequence_gate(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    area_key = WebHostAreaKey(window_pointer=10, area_pointer=20)
    plan = plan_web_window_session(
        plugin_id="plugin.host",
        client_key="client.host",
        window_key="ime-seed",
        spec=WebWindowSpec(app=web.local_app("index.html"), size=web.window_size((200, 100))),
        default_root=tmp_path,
        area_key=area_key,
    )
    registry = WebWindowRegistry()
    registry.register(replace(plan.record, viewport=WebViewportSize(width=100, height=50)))
    registry.bind_session(
        plugin_id="plugin.host",
        window_key="ime-seed",
        session_id="session-ime-seed",
        surface_id="surface-session-ime-seed",
    )
    rect = WebWindowRect(x=20, y=30, width=200, height=100)
    registry.update_geometry(
        plugin_id="plugin.host",
        window_key="ime-seed",
        rect=rect,
        viewport=WebViewportSize(width=100, height=50),
        pixel_size=WebBackingPixelSize(width=200, height=100),
        scale_factor=2.0,
    )
    registry.focus(plugin_id="plugin.host", window_key="ime-seed")
    session = replace(
        _session_from_request(plan.session_request, session_id="session-ime-seed"),
        rect=rect,
        css_viewport_size=WebViewportSize(width=100, height=50),
        pixel_size=WebBackingPixelSize(width=200, height=100),
        scale_factor=2.0,
    )
    runtime = _FakeLoopRuntime((session,))
    old_composition = WebIMEViewportRect(
        sequence=10,
        x=5.0,
        y=10.0,
        width=2.0,
        height=6.0,
        surface_id="surface-session-ime-seed",
        source=WebIMEViewportRectSource.COMPOSITION,
    )
    probe_seed = WebIMEViewportRect(
        sequence=11,
        x=25.0,
        y=10.0,
        width=2.0,
        height=6.0,
        surface_id="surface-session-ime-seed",
        source=WebIMEViewportRectSource.PROBE,
    )
    runtime.ime_rects_by_source[("session-ime-seed", WebIMEViewportRectSource.COMPOSITION)] = old_composition
    runtime.ime_rects_by_source[("session-ime-seed", WebIMEViewportRectSource.PROBE)] = probe_seed
    state = WebHostPointerState(
        focused_session_id="session-ime-seed",
        focused_window_key=("plugin.host", "ime-seed"),
        ime_session_id="session-ime-seed",
        ime_window_key=("plugin.host", "ime-seed"),
        ime_rect_min_sequence=11,
    )

    seeded = refresh_web_host_ime_candidate_rect(
        registry=registry,
        runtime=runtime,
        state=state,
        request_probe=False,
        source_preference=(WebIMEViewportRectSource.PROBE,),
        consume_sequence_gate=False,
    )
    stale_composition = refresh_web_host_ime_candidate_rect(
        registry=registry,
        runtime=runtime,
        state=state,
        request_probe=False,
        source_preference=(WebIMEViewportRectSource.COMPOSITION,),
    )

    assert _require_candidate(seeded.candidate_rect).viewport_rect.source is WebIMEViewportRectSource.PROBE
    assert state.ime_rect_min_sequence == 11
    assert stale_composition.candidate_rect is None
