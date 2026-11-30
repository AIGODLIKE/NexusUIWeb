from __future__ import annotations

import ctypes
from typing import cast

import pytest

from nexus_web.runtime.input.ime.platform.protocols import IMECompositionRect
from nexus_web.runtime.input.ime.platform.windows import positioning


def test_resolve_geometry_snapshot_projects_caret_and_surface_rect(monkeypatch: pytest.MonkeyPatch) -> None:
    class _FakeUser32:
        def GetClientRect(self, hwnd: int, rect_pointer: object) -> bool:
            assert hwnd == 500
            rect = ctypes.cast(cast(ctypes.c_void_p, rect_pointer), ctypes.POINTER(positioning.RECT)).contents
            rect.left = 0
            rect.top = 0
            rect.right = 800
            rect.bottom = 600
            return True

        def ClientToScreen(self, hwnd: int, point_pointer: object) -> bool:
            assert hwnd == 500
            point = ctypes.cast(cast(ctypes.c_void_p, point_pointer), ctypes.POINTER(positioning.POINT)).contents
            point.x += 1000
            point.y += 2000
            return True

    monkeypatch.setattr(positioning, "IS_WINDOWS", True)
    monkeypatch.setattr(positioning, "get_user32", lambda: _FakeUser32())

    snapshot = positioning.resolve_geometry_snapshot(
        IMECompositionRect(
            region_x=10,
            region_y=20,
            x=30.0,
            y=40.0,
            width=5.0,
            height=10.0,
            surface_x=20.0,
            surface_y=30.0,
            surface_width=200.0,
            surface_height=100.0,
        ),
        hwnd=500,
    )

    assert snapshot is not None
    assert (
        snapshot.client_rect.left,
        snapshot.client_rect.top,
        snapshot.client_rect.right,
        snapshot.client_rect.bottom,
    ) == (
        40,
        530,
        45,
        540,
    )
    assert (
        snapshot.screen_rect.left,
        snapshot.screen_rect.top,
        snapshot.screen_rect.right,
        snapshot.screen_rect.bottom,
    ) == (
        1040,
        2530,
        1045,
        2540,
    )
    assert snapshot.surface_screen_rect is not None
    assert (
        snapshot.surface_screen_rect.left,
        snapshot.surface_screen_rect.top,
        snapshot.surface_screen_rect.right,
        snapshot.surface_screen_rect.bottom,
    ) == (1030, 2450, 1230, 2550)
