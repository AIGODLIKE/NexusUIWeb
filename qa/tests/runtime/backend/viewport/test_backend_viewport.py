from __future__ import annotations

from dataclasses import replace
from types import ModuleType, SimpleNamespace

import pytest

from nexus_web import backend as blender_backend
from nexus_web.backend import (
    environment as backend_environment,
)
from nexus_web.backend.runtime_downloader import panel as backend_runtime_downloader_panel
from nexus_web.backend.viewport import area as backend_area
from nexus_web.backend.viewport import draw as backend_draw
from nexus_web.backend.viewport.display import metrics as backend_display
from nexus_web.host import runtime_downloader as host_runtime_downloader_services
from nexus_web.host.input.events import activation as host_event_activation
from nexus_web.host.window import layer_coordination as host_layer_coordination
from qa.tests.runtime.backend._backend_fixtures import (
    _fake_node_area,
    _fake_region,
    _fake_view3d_area,
    _fake_window,
    _FakeDrawBpyEnvironment,
    _fps_gate_refresh_hz,
    _paint,
    _unit_display_scale,
)


def test_redraw_fps_gate_throttles_within_interval(monkeypatch: pytest.MonkeyPatch) -> None:
    now_values = iter((100.0, 100.0 + 1.0 / 200.0, 100.0 + 1.0 / 100.0))
    monkeypatch.setattr(backend_draw._time, "perf_counter", lambda: next(now_values))
    monkeypatch.setattr(backend_draw, "_next_redraw_perf_by_area", {})
    monkeypatch.setattr(backend_display, "current_display_refresh_hz", _fps_gate_refresh_hz)

    assert backend_draw._redraw_fps_gate_open(10, 20) is True
    assert backend_draw._redraw_fps_gate_open(10, 20) is False
    assert backend_draw._redraw_fps_gate_open(10, 20) is True


def test_redraw_fps_gate_is_per_area(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backend_draw._time, "perf_counter", lambda: 100.0)
    monkeypatch.setattr(backend_draw, "_next_redraw_perf_by_area", {})
    monkeypatch.setattr(backend_display, "current_display_refresh_hz", _fps_gate_refresh_hz)

    assert backend_draw._redraw_fps_gate_open(10, 20) is True
    assert backend_draw._redraw_fps_gate_open(10, 20) is False
    assert backend_draw._redraw_fps_gate_open(10, 30) is True


def test_redraw_fps_gate_keeps_display_phase_after_late_poll(monkeypatch: pytest.MonkeyPatch) -> None:
    interval = 1.0 / 144.0
    now_values = iter((100.0, 100.0 + interval + 0.001, 100.0 + 2.0 * interval + 0.0005))
    monkeypatch.setattr(backend_draw._time, "perf_counter", lambda: next(now_values))
    monkeypatch.setattr(backend_draw, "_next_redraw_perf_by_area", {})
    monkeypatch.setattr(backend_display, "current_display_refresh_hz", _fps_gate_refresh_hz)

    assert backend_draw._redraw_fps_gate_open(10, 20) is True
    assert backend_draw._redraw_fps_gate_open(10, 20) is True
    assert backend_draw._redraw_fps_gate_open(10, 20) is True


def test_redraw_fps_gate_allows_early_tolerance_and_keeps_phase(monkeypatch: pytest.MonkeyPatch) -> None:
    interval = 1.0 / 144.0
    now_values = iter(
        (
            100.0,
            100.0 + interval - 0.0005,
            100.0 + interval - 0.0001,
            100.0 + 2.0 * interval - 0.0005,
        )
    )
    monkeypatch.setattr(backend_draw._time, "perf_counter", lambda: next(now_values))
    monkeypatch.setattr(backend_draw, "_next_redraw_perf_by_area", {})
    monkeypatch.setattr(backend_display, "current_display_refresh_hz", _fps_gate_refresh_hz)

    assert backend_draw._redraw_fps_gate_open(10, 20) is True
    assert backend_draw._redraw_fps_gate_open(10, 20) is True
    assert backend_draw._redraw_fps_gate_open(10, 20) is False
    assert backend_draw._redraw_fps_gate_open(10, 20) is True
    assert backend_draw._next_redraw_perf_by_area[(10, 20)][0] == pytest.approx(100.0 + 3.0 * interval)


def test_list_area_candidates_captures_space_tree_and_skips_missing_window_region(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shader_current = _fake_node_area(area_pointer=20, tree_type="ShaderNodeTree")
    geometry = _fake_node_area(area_pointer=30, tree_type="GeometryNodeTree")
    no_window_region = _fake_node_area(
        area_pointer=40,
        tree_type="ShaderNodeTree",
        regions=[_fake_region("HEADER", 0, 0, 800, 24)],
    )
    other_shader = _fake_node_area(area_pointer=50, tree_type="ShaderNodeTree")
    active_window = _fake_window(window_pointer=10, areas=(geometry, shader_current, no_window_region))
    other_window = _fake_window(window_pointer=11, areas=(other_shader,))
    context = SimpleNamespace(
        window=active_window,
        area=shader_current,
        screen=active_window.screen,
        window_manager=SimpleNamespace(windows=(active_window, other_window)),
    )
    module = ModuleType("bpy")
    module.__dict__["context"] = context
    monkeypatch.setattr(backend_area.environment, "load_bpy_module", lambda: module)

    candidates = backend_area.list_area_candidates(context)

    assert [(item.area_pointer, item.tree_type, item.is_current) for item in candidates] == [
        (20, "ShaderNodeTree", True),
        (30, "GeometryNodeTree", False),
        (50, "ShaderNodeTree", False),
    ]
    assert all(item.space_type == "NODE_EDITOR" for item in candidates)
    assert all(item.window_region.region_type == "WINDOW" for item in candidates)


def test_list_area_candidates_keeps_active_window_before_other_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_window_area = _fake_node_area(area_pointer=10, tree_type="ShaderNodeTree")
    current_area = _fake_node_area(area_pointer=20, tree_type="ShaderNodeTree")
    active_extra_area = _fake_node_area(area_pointer=30, tree_type="ShaderNodeTree")
    first_window = _fake_window(window_pointer=11, areas=(first_window_area,))
    active_window = _fake_window(window_pointer=12, areas=(current_area, active_extra_area))
    context = SimpleNamespace(
        window=active_window,
        area=current_area,
        screen=active_window.screen,
        window_manager=SimpleNamespace(windows=(first_window, active_window)),
    )
    module = ModuleType("bpy")
    module.__dict__["context"] = context
    monkeypatch.setattr(backend_area.environment, "load_bpy_module", lambda: module)

    candidates = backend_area.list_area_candidates(context)

    assert [item.area_pointer for item in candidates] == [20, 30, 10]
    assert [item.window_index for item in candidates] == [-1, -1, 0]


def test_list_window_area_lifecycle_snapshots_captures_fullscreen_and_space_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    spaces = (
        SimpleNamespace(as_pointer=lambda: 101),
        SimpleNamespace(as_pointer=lambda: 102),
    )
    area = SimpleNamespace(type="VIEW_3D", as_pointer=lambda: 20, spaces=spaces)
    window = _fake_window(window_pointer=10, areas=(area,), fullscreen=True)
    context = SimpleNamespace(
        window=window,
        area=area,
        screen=window.screen,
        window_manager=SimpleNamespace(windows=(window,)),
    )
    module = ModuleType("bpy")
    module.__dict__["context"] = context
    monkeypatch.setattr(backend_area.environment, "load_bpy_module", lambda: module)

    snapshots = backend_area.list_window_area_lifecycle_snapshots(context)

    assert backend_area.current_context_area_space_pointers(context) == (101, 102)
    assert len(snapshots) == 1
    assert snapshots[0].window_pointer == 10
    assert snapshots[0].fullscreen is True
    assert [(item.area_pointer, item.space_pointers) for item in snapshots[0].areas] == [(20, (101, 102))]


def _mock_downloader_areas(
    monkeypatch: pytest.MonkeyPatch, candidates: tuple[backend_area.BlenderAreaCandidateSnapshot, ...]
) -> None:
    def find_area(_context: object, *, window_pointer: int, area_pointer: int) -> object | None:
        for candidate in candidates:
            if (candidate.window_pointer, candidate.area_pointer) == (window_pointer, area_pointer):
                region = candidate.window_region
                return _fake_view3d_area(
                    [_fake_region("WINDOW", region.x, region.y, region.width, region.height)],
                    area_pointer=area_pointer,
                )
        return None

    monkeypatch.setattr(backend_runtime_downloader_panel, "find_bindable_area_by_key", find_area)


def test_downloader_panel_target_skips_tiny_current_area_and_uses_largest_fit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def candidate(
        area_pointer: int,
        width: int,
        height: int,
        *,
        current: bool = False,
    ) -> backend_area.BlenderAreaCandidateSnapshot:
        return backend_area.BlenderAreaCandidateSnapshot(
            window_pointer=10,
            area_pointer=area_pointer,
            area_type="VIEW_3D",
            space_type="VIEW_3D",
            tree_type=None,
            window_region=backend_area.AreaRegionSnapshot("WINDOW", 0, 0, width, height),
            is_current=current,
            window_index=0,
            area_index=area_pointer,
        )

    candidates = (
        candidate(1, 800, 140, current=True),
        candidate(2, 500, 400),
        candidate(3, 1000, 700),
    )
    _mock_downloader_areas(monkeypatch, candidates)
    monkeypatch.setattr(backend_area, "list_area_candidates", lambda: candidates)
    monkeypatch.setattr(backend_runtime_downloader_panel, "current_web_window_display_scale", _unit_display_scale)

    target = host_runtime_downloader_services.WebHostRuntimeDownloaderServices().preferred_panel_trigger()

    assert target is not None
    assert (target.window_pointer, target.area_pointer) == (10, 3)


def test_downloader_panel_target_keeps_current_area_when_it_fits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    current = backend_area.BlenderAreaCandidateSnapshot(
        window_pointer=10,
        area_pointer=1,
        area_type="VIEW_3D",
        space_type="VIEW_3D",
        tree_type=None,
        window_region=backend_area.AreaRegionSnapshot("WINDOW", 0, 0, 500, 400),
        is_current=True,
        window_index=0,
        area_index=0,
    )
    larger = replace(
        current,
        area_pointer=2,
        window_region=backend_area.AreaRegionSnapshot("WINDOW", 0, 0, 1000, 700),
        is_current=False,
    )
    _mock_downloader_areas(monkeypatch, (current, larger))
    monkeypatch.setattr(backend_area, "list_area_candidates", lambda: (current, larger))
    monkeypatch.setattr(backend_runtime_downloader_panel, "current_web_window_display_scale", _unit_display_scale)

    target = host_runtime_downloader_services.WebHostRuntimeDownloaderServices().preferred_panel_trigger()

    assert target is not None
    assert (target.window_pointer, target.area_pointer) == (10, 1)


def test_downloader_panel_frame_requires_current_window_region_to_fit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    regions = [_fake_region("WINDOW", 100, 50, 800, 140)]
    area = _fake_view3d_area(regions)

    def find_area(_context: object, *, window_pointer: int, area_pointer: int) -> object:
        del window_pointer, area_pointer
        return area

    monkeypatch.setattr(backend_runtime_downloader_panel, "current_web_window_display_scale", _unit_display_scale)
    monkeypatch.setattr(backend_runtime_downloader_panel, "find_bindable_area_by_key", find_area)

    assert backend_runtime_downloader_panel.panel_frame_for_downloader(10, 20) is None
    regions[0] = _fake_region("WINDOW", 100, 50, 500, 400)
    frame = backend_runtime_downloader_panel.panel_frame_for_downloader(10, 20)
    assert frame is not None and frame.offset_x == 0.0
    regions.append(_fake_region("TOOLS", 100, 50, 80, 400))
    frame = backend_runtime_downloader_panel.panel_frame_for_downloader(10, 20)
    assert frame is not None and frame.offset_x == 80.0
    regions.append(_fake_region("UI", 480, 50, 120, 400))
    assert backend_runtime_downloader_panel.panel_frame_for_downloader(10, 20) is None
    regions[-1] = _fake_region("UI", 599, 50, 1, 1)
    assert backend_runtime_downloader_panel.panel_frame_for_downloader(10, 20) is not None


def test_downloader_panel_interaction_requires_event_bridge_and_web_layer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable_event_bridge(_window_pointer: int) -> bool:
        return False

    def available_event_bridge(_window_pointer: int) -> bool:
        return True

    raised: list[bool] = []
    monkeypatch.setattr(host_event_activation, "ensure_web_host_event_bridge_for_window", unavailable_event_bridge)
    monkeypatch.setattr(host_layer_coordination, "ensure_web_layer_on_top", lambda: raised.append(True))
    services = host_runtime_downloader_services.WebHostRuntimeDownloaderServices()

    assert services.ensure_panel_interaction(10) is False
    assert raised == []

    monkeypatch.setattr(host_event_activation, "ensure_web_host_event_bridge_for_window", available_event_bridge)
    monkeypatch.setattr(
        host_layer_coordination,
        "ensure_web_layer_on_top",
        lambda: SimpleNamespace(success=False),
    )
    assert services.ensure_panel_interaction(10) is False

    monkeypatch.setattr(
        host_layer_coordination,
        "ensure_web_layer_on_top",
        lambda: SimpleNamespace(success=True),
    )
    assert services.ensure_panel_interaction(10) is True


def test_area_point_flags_over_blocking_panel_when_cursor_over_ui_region() -> None:
    window = SimpleNamespace(as_pointer=lambda: 1)
    area = _fake_view3d_area(
        [
            _fake_region("WINDOW", 0, 0, 800, 600),
            _fake_region("UI", 600, 0, 200, 600),
        ]
    )

    over_ui = backend_area._area_point_for_window_area(window, area, window_x=700.0, window_y=300.0)
    over_content = backend_area._area_point_for_window_area(window, area, window_x=300.0, window_y=300.0)

    assert over_ui is not None
    assert over_ui.over_blocking_panel is True
    assert (over_ui.region_x, over_ui.region_y) == (700.0, 300.0)
    assert over_content is not None
    assert over_content.over_blocking_panel is False


def test_area_point_ignores_collapsed_zero_width_panel() -> None:
    # A collapsed panel reports zero width, so the half-open region hit test
    # rejects it and over_blocking_panel stays False (the point still belongs to
    # the Web window beneath).
    window = SimpleNamespace(as_pointer=lambda: 1)
    area = _fake_view3d_area(
        [
            _fake_region("WINDOW", 0, 0, 800, 600),
            _fake_region("UI", 800, 0, 0, 600),
        ]
    )

    snapshot = backend_area._area_point_for_window_area(window, area, window_x=799.0, window_y=300.0)

    assert snapshot is not None
    assert snapshot.over_blocking_panel is False


def test_area_at_window_point_propagates_over_blocking_panel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = SimpleNamespace(as_pointer=lambda: 1)
    area = _fake_view3d_area(
        [
            _fake_region("WINDOW", 0, 0, 800, 600),
            _fake_region("TOOLS", 0, 0, 120, 600),
        ]
    )
    context = SimpleNamespace(window=window)

    def _iter_areas(_context: object, _window: object) -> tuple[object, ...]:
        del _context, _window
        return (area,)

    monkeypatch.setattr(backend_area, "_iter_window_bindable_areas", _iter_areas)

    snapshot = blender_backend.area_at_window_point(context, window_x=60.0, window_y=300.0)

    assert snapshot is not None
    assert snapshot.over_blocking_panel is True


def test_raise_bindable_draw_handlers_keeps_new_handler_live(monkeypatch: pytest.MonkeyPatch) -> None:
    env = _FakeDrawBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    redraw_cache = {(10, 20): (100.0, 1.0 / 144.0)}
    monkeypatch.setattr(backend_draw, "_next_redraw_perf_by_area", redraw_cache)
    painted: list[str] = []

    first = blender_backend.add_bindable_draw_handlers(lambda: painted.append("first"))
    _paint(env.space, first)
    assert painted == ["first"]

    second = blender_backend.raise_bindable_draw_handlers(lambda: painted.append("second"), first)

    assert backend_draw._next_redraw_perf_by_area == redraw_cache
    # The previous handler is gone and the freshly raised handler still paints:
    # raising reads the generation without bumping, so the new guard stays valid.
    first_handle = first["VIEW_3D"]
    assert isinstance(first_handle, str)
    assert first_handle not in env.space.handlers
    _paint(env.space, second)
    assert painted == ["first", "second"]


def test_add_then_remove_double_bump_neutralises_new_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    # Regression guard documenting why raise_bindable_draw_handlers exists: routing
    # a layer raise through the generic add + remove bumps the generation twice, so
    # the just-added handler's captured generation no longer matches current and it
    # silently stops painting. That double bump is the cross-host disappear bug.
    env = _FakeDrawBpyEnvironment()
    monkeypatch.setattr(backend_environment, "load_bpy_module", lambda: env.module)
    monkeypatch.setattr(backend_draw, "_next_redraw_perf_by_area", {(10, 20): (100.0, 1.0 / 144.0)})
    painted: list[str] = []

    previous = blender_backend.add_bindable_draw_handlers(lambda: painted.append("previous"))
    raised = blender_backend.add_bindable_draw_handlers(lambda: painted.append("raised"))
    blender_backend.remove_bindable_draw_handlers(previous)

    assert backend_draw._next_redraw_perf_by_area == {}
    _paint(env.space, raised)
    assert painted == []


def test_quad_view_hit_preserves_region_identity_and_local_coordinates(monkeypatch: pytest.MonkeyPatch) -> None:
    first = SimpleNamespace(type="WINDOW", x=0, y=0, width=400, height=300, as_pointer=lambda: 6)
    second = SimpleNamespace(type="WINDOW", x=400, y=0, width=400, height=300, as_pointer=lambda: 7)
    area = _fake_view3d_area([first, second])
    context = SimpleNamespace(window=SimpleNamespace(as_pointer=lambda: 1))

    def areas(_context: object, _window: object) -> tuple[object, ...]:
        return (area,)

    monkeypatch.setattr(backend_area, "_iter_window_bindable_areas", areas)
    point = blender_backend.area_at_window_point(context, window_x=450, window_y=50)
    assert point is not None and point.region_pointer == 7
    assert (point.region_x, point.region_y) == (50, 50)
