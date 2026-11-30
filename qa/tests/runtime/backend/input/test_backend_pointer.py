from __future__ import annotations

import ctypes
from types import SimpleNamespace

import pytest

from nexus_web.backend.input.pointer import macos as backend_cursor_macos
from nexus_web.backend.input.pointer import windows as backend_cursor_windows
from nexus_web.runtime.input.ime.platform.macos import positioning as macos_positioning
from nexus_web.runtime.input.protocol import (
    WEB_POINTER_BUTTON_LEFT,
    WEB_POINTER_BUTTON_MIDDLE,
    WEB_POINTER_BUTTON_RIGHT,
)
from qa.tests.runtime.backend._backend_fixtures import (
    _FakeCursorKernel32,
    _FakeCursorUser32,
    _FakeWindow,
)


def test_windows_current_cursor_point_converts_client_y_to_blender_window_y(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user32 = _FakeCursorUser32(client_height=600)
    kernel32 = _FakeCursorKernel32()
    monkeypatch.setattr(backend_cursor_windows, "IS_WINDOWS", True)
    monkeypatch.setattr(backend_cursor_windows, "_get_user32", lambda: user32)
    monkeypatch.setattr(backend_cursor_windows, "_get_kernel32", lambda: kernel32)

    assert backend_cursor_windows.current_window_cursor_point() == (120.0, 569.0)


def test_windows_cursor_lease_targets_hovered_root_on_current_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user32 = _FakeCursorUser32(hwnd=123, process_id=200, thread_id=300)
    monkeypatch.setattr(backend_cursor_windows, "_get_user32", lambda: user32)
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_kernel32",
        lambda: _FakeCursorKernel32(process_id=200, thread_id=300),
    )

    assert backend_cursor_windows._resolve_current_process_cursor_root_hwnd() == 123

    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_kernel32",
        lambda: _FakeCursorKernel32(process_id=200, thread_id=999),
    )
    assert backend_cursor_windows._resolve_current_process_cursor_root_hwnd() is None


@pytest.mark.parametrize(
    ("swapped", "pressed_virtual_key", "expected"),
    (
        (False, 0x01, WEB_POINTER_BUTTON_LEFT),
        (False, 0x02, WEB_POINTER_BUTTON_RIGHT),
        (True, 0x01, WEB_POINTER_BUTTON_RIGHT),
        (True, 0x02, WEB_POINTER_BUTTON_LEFT),
        (False, 0x04, WEB_POINTER_BUTTON_MIDDLE),
    ),
)
def test_windows_pressed_pointer_buttons_follow_logical_swap_mapping(
    monkeypatch: pytest.MonkeyPatch,
    swapped: bool,
    pressed_virtual_key: int,
    expected: int,
) -> None:
    user32 = _FakeCursorUser32(
        pressed_virtual_keys=(pressed_virtual_key,),
        swapped_buttons=swapped,
    )
    kernel32 = _FakeCursorKernel32()
    monkeypatch.setattr(backend_cursor_windows, "_get_user32", lambda: user32)
    monkeypatch.setattr(backend_cursor_windows, "_get_kernel32", lambda: kernel32)
    context = SimpleNamespace(window=_FakeWindow(10))
    backend_cursor_windows.clear_all_windows_native_window_contexts()
    assert backend_cursor_windows.prepare_windows_native_window_context(context) == user32.hwnd

    assert backend_cursor_windows.current_windows_pressed_pointer_buttons(context) == expected


def test_windows_pressed_pointer_buttons_are_unavailable_outside_foreground_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user32 = _FakeCursorUser32(process_id=999, pressed_virtual_keys=(0x01,))
    monkeypatch.setattr(backend_cursor_windows, "_get_user32", lambda: user32)
    monkeypatch.setattr(backend_cursor_windows, "_get_kernel32", lambda: _FakeCursorKernel32(process_id=200))

    assert (
        backend_cursor_windows.current_windows_pressed_pointer_buttons(SimpleNamespace(window=_FakeWindow(10))) is None
    )


def test_windows_pressed_pointer_buttons_reject_other_blender_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = SimpleNamespace(window=_FakeWindow(10))
    first = _FakeCursorUser32(hwnd=100, pressed_virtual_keys=(0x01,))
    kernel32 = _FakeCursorKernel32(process_id=200, thread_id=300)
    monkeypatch.setattr(backend_cursor_windows, "_get_user32", lambda: first)
    monkeypatch.setattr(backend_cursor_windows, "_get_kernel32", lambda: kernel32)
    backend_cursor_windows.clear_all_windows_native_window_contexts()
    assert backend_cursor_windows.prepare_windows_native_window_context(context) == 100

    second = _FakeCursorUser32(hwnd=200, pressed_virtual_keys=(0x01,))
    monkeypatch.setattr(backend_cursor_windows, "_get_user32", lambda: second)

    assert backend_cursor_windows.current_windows_pressed_pointer_buttons(context) is None


def test_macos_pressed_pointer_buttons_read_session_state_for_a_blender_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(backend_cursor_macos, "is_macos", lambda: True)
    buttons_read: list[int] = []

    def read_button(source: int, button: int) -> bool:
        assert source == 0
        buttons_read.append(button)
        return button in {0, 2, 7}

    monkeypatch.setattr(backend_cursor_macos, "_quartz_button_state", lambda: read_button)
    context = SimpleNamespace(window=_FakeWindow(10))

    assert backend_cursor_macos.current_macos_pressed_pointer_buttons(context) == (
        WEB_POINTER_BUTTON_LEFT | WEB_POINTER_BUTTON_MIDDLE
    )

    assert backend_cursor_macos.current_macos_pressed_pointer_buttons(object()) is None
    assert buttons_read == [0, 1, 2]


def test_macos_cursor_sampling_keeps_current_scale_without_ime_view_refresh(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve_window(window_ptr: int) -> int | None:
        return 21 if window_ptr == 10 else None

    def resolve_class(_name: str) -> ctypes.c_void_p:
        return ctypes.c_void_p(1)

    monkeypatch.setattr(backend_cursor_macos, "is_macos", lambda: True)
    monkeypatch.setattr(backend_cursor_macos, "resolve_native_window", resolve_window)
    monkeypatch.setattr(backend_cursor_macos, "cls", resolve_class)

    def cursor_send(*, selector: str, **_kwargs: object) -> object:
        assert selector == "mouseLocation"
        return backend_cursor_macos.NSPoint(100.0, 200.0)

    scales = iter((2.0, 1.0))

    def current_scale(window: ctypes.c_void_p, selector: str) -> float:
        assert window.value == 21
        assert selector == "backingScaleFactor"
        return next(scales)

    def local_point(
        window: ctypes.c_void_p, selector: str, point: macos_positioning.NSPoint
    ) -> macos_positioning.NSPoint:
        assert window.value == 21
        assert selector == "convertPointFromScreen:"
        return macos_positioning.NSPoint(point.x - 10.0, point.y - 20.0)

    monkeypatch.setattr(backend_cursor_macos, "objc_send", cursor_send)
    monkeypatch.setattr(macos_positioning, "msg0_double", current_scale)
    monkeypatch.setattr(macos_positioning, "msg1_nspoint", local_point)
    context = SimpleNamespace(window=_FakeWindow(10))

    assert backend_cursor_macos.current_macos_window_cursor_point(context) == (180.0, 360.0)
    assert backend_cursor_macos.current_macos_window_cursor_point(context) == (90.0, 180.0)
