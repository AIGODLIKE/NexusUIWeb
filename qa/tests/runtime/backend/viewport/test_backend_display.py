from __future__ import annotations

import ctypes
from types import ModuleType
from typing import cast

import pytest

from nexus_web import backend as blender_backend
from nexus_web.backend import (
    environment as backend_environment,
)
from nexus_web.backend.viewport import area as backend_area
from nexus_web.backend.viewport.display import common as backend_display_common
from nexus_web.backend.viewport.display import macos as backend_display_macos
from nexus_web.backend.viewport.display import metrics as backend_display
from nexus_web.backend.viewport.display import windows as backend_display_windows
from qa.tests.runtime.backend._backend_fixtures import (
    _FakeDisplayUser32,
    _FakeGpuState,
)


def test_run_with_alpha_blend_restores_previous_gpu_state(monkeypatch: pytest.MonkeyPatch) -> None:
    state = _FakeGpuState(blend="NONE")
    gpu_module = ModuleType("gpu")
    gpu_module.__dict__["state"] = state
    monkeypatch.setattr(backend_environment, "load_gpu_module", lambda: gpu_module)
    seen_blends: list[str] = []

    def callback() -> str:
        seen_blends.append(state.blend_get())
        return "drawn"

    assert blender_backend.run_with_alpha_blend(callback) == "drawn"

    assert seen_blends == ["ALPHA"]
    assert state.calls == [
        ("get", "NONE"),
        ("set", "ALPHA"),
        ("get", "ALPHA"),
        ("set", "NONE"),
    ]


def test_run_with_alpha_blend_restores_previous_gpu_state_when_callback_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _FakeGpuState(blend="NONE")
    gpu_module = ModuleType("gpu")
    gpu_module.__dict__["state"] = state
    monkeypatch.setattr(backend_environment, "load_gpu_module", lambda: gpu_module)

    def callback() -> str:
        raise RuntimeError("draw failed")

    with pytest.raises(RuntimeError, match="draw failed"):
        blender_backend.run_with_alpha_blend(callback)

    assert state.calls == [
        ("get", "NONE"),
        ("set", "ALPHA"),
        ("set", "NONE"),
    ]


def test_current_display_refresh_hz_caches_per_window(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object | None] = []
    window = object()
    now_values = iter((10.0, 10.25))
    monkeypatch.setattr(backend_display, "_display_refresh_cache_by_window", {})
    monkeypatch.setattr(backend_display._time, "perf_counter", lambda: next(now_values))

    def find_window(_window_pointer: int) -> object | None:
        return window

    monkeypatch.setattr(backend_area, "find_window_by_pointer", find_window)

    def resolve(window_value: object | None) -> float | None:
        calls.append(window_value)
        return 60.0

    monkeypatch.setattr(backend_display, "_resolve_display_refresh_hz", resolve)

    assert blender_backend.current_display_refresh_hz(window_pointer=10) == 60.0
    assert blender_backend.current_display_refresh_hz(window_pointer=10) == 60.0

    assert calls == [window]


def test_current_display_refresh_hz_retries_after_cache_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object | None] = []
    window = object()
    now_values = iter((10.0, 12.0))
    monkeypatch.setattr(backend_display, "_display_refresh_cache_by_window", {})
    monkeypatch.setattr(backend_display._time, "perf_counter", lambda: next(now_values))

    def find_window(_window_pointer: int) -> object | None:
        return window

    monkeypatch.setattr(backend_area, "find_window_by_pointer", find_window)

    def resolve(window_value: object | None) -> float | None:
        calls.append(window_value)
        return 120.0

    monkeypatch.setattr(backend_display, "_resolve_display_refresh_hz", resolve)

    assert blender_backend.current_display_refresh_hz(window_pointer=10) == 120.0
    assert blender_backend.current_display_refresh_hz(window_pointer=10) == 120.0

    assert calls == [window, window]


def test_web_helper_frame_rate_caps_at_144() -> None:
    assert backend_display_common.web_frame_rate_for_refresh_hz(240.0) == 144


def test_web_helper_frame_rate_has_low_latency_floor() -> None:
    assert backend_display_common.web_frame_rate_for_refresh_hz(24.0) == 120


def test_web_helper_frame_rate_keeps_low_refresh_displays_at_low_latency_floor() -> None:
    assert backend_display_common.web_frame_rate_for_refresh_hz(59.4) == 120
    assert backend_display_common.web_frame_rate_for_refresh_hz(59.5) == 120


def test_web_helper_frame_rate_falls_back_to_low_latency_floor_when_query_fails() -> None:
    assert backend_display_common.web_frame_rate_for_refresh_hz(None) == 120
    assert backend_display_common.web_frame_rate_for_refresh_hz("unknown") == 120
    assert backend_display_common.web_frame_rate_for_refresh_hz(float("nan")) == 120
    assert backend_display_common.web_frame_rate_for_refresh_hz(float("inf")) == 120


def test_web_helper_frame_rate_uses_highest_connected_display() -> None:
    highest = backend_display_common.highest_normalized_display_refresh_hz((60.0, 119.6, 75.0))

    assert highest == 119.6
    assert backend_display_common.web_frame_rate_for_refresh_hz(highest) == 120


def test_current_web_frame_rate_uses_highest_display_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(backend_display, "highest_display_refresh_hz", lambda: 165.0)

    assert blender_backend.current_web_frame_rate() == 144


def test_macos_window_display_ownership_uses_largest_overlap(monkeypatch: pytest.MonkeyPatch) -> None:
    bounds = {
        1: backend_display_macos._CGRect(
            backend_display_macos._CGPoint(0.0, 0.0),
            backend_display_macos._CGSize(100.0, 100.0),
        ),
        2: backend_display_macos._CGRect(
            backend_display_macos._CGPoint(100.0, 0.0),
            backend_display_macos._CGSize(100.0, 100.0),
        ),
    }

    class _CoreGraphics:
        @staticmethod
        def CGMainDisplayID() -> int:
            return 1

        @staticmethod
        def CGDisplayBounds(display_id: int) -> object:
            return bounds[display_id]

    def active_display_ids(_core: object) -> tuple[int, int]:
        return (1, 2)

    monkeypatch.setattr(backend_display_macos, "_active_display_ids", active_display_ids)
    core_graphics = cast(ctypes.CDLL, _CoreGraphics())

    assert backend_display_macos._display_id_for_window_rect(core_graphics, (70, 10, 80, 80)) == 2
    assert backend_display_macos._display_id_for_window_rect(core_graphics, (50, 10, 100, 80)) == 2
    assert backend_display_macos._display_id_for_window_rect(core_graphics, (240, 10, 20, 20)) == 2


def test_windows_highest_display_refresh_uses_attached_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    attached = backend_display_windows._DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
    user32 = _FakeDisplayUser32(
        (
            ("\\\\.\\DISPLAY1", attached, 60),
            ("\\\\.\\DISPLAY2", attached, 120),
            ("\\\\.\\DISPLAY3", 0, 240),
            ("\\\\.\\DISPLAY4", attached, None),
        )
    )

    def load_windll(_name: str, *, tag: str) -> _FakeDisplayUser32:
        del _name, tag
        return user32

    monkeypatch.setattr(backend_display_windows, "_load_windll", load_windll)

    assert backend_display_windows.resolve_highest_display_refresh_hz_windows() == 120.0
    assert user32.settings_calls == [
        ("\\\\.\\DISPLAY1", backend_display_windows._ENUM_CURRENT_SETTINGS),
        ("\\\\.\\DISPLAY2", backend_display_windows._ENUM_CURRENT_SETTINGS),
        ("\\\\.\\DISPLAY4", backend_display_windows._ENUM_CURRENT_SETTINGS),
    ]
