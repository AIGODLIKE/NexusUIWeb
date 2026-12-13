from __future__ import annotations

import ctypes
from types import SimpleNamespace
from typing import Protocol, cast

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
    _WinFunction,
)


class _ByrefLike(Protocol):
    _obj: object


class _IntValueLike(Protocol):
    value: int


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


def _make_inactive_cursor_user32(
    *,
    foreground_hwnd: int,
    hovered_hwnd: int,
    process_hwnds: frozenset[int],
    client_x: int = 120,
    client_y: int = 30,
) -> _FakeCursorUser32:
    user32 = _FakeCursorUser32(hwnd=100, process_id=200, thread_id=300, client_height=600)

    def _get_window_thread_process_id(hwnd: object, pid_ptr: object) -> int:
        raw = int(cast(int, hwnd))
        is_current = raw in process_hwnds
        cast(_IntValueLike, cast(_ByrefLike, pid_ptr)._obj).value = 200 if is_current else 999
        return 300 if is_current else 999

    def _screen_to_client(_hwnd: object, point_ptr: object) -> int:
        point = cast(backend_cursor_windows.POINT, cast(_ByrefLike, point_ptr)._obj)
        point.x = client_x
        point.y = client_y
        return 1

    def _get_ancestor(_window: object, _flags: object) -> int:
        return hovered_hwnd

    user32.GetForegroundWindow = _WinFunction(lambda: foreground_hwnd)
    user32.GetAncestor = _WinFunction(_get_ancestor)
    user32.GetWindowThreadProcessId = _WinFunction(_get_window_thread_process_id)
    user32.ScreenToClient = _WinFunction(_screen_to_client)
    return user32


def test_windows_inactive_hovered_cursor_point_reuses_bound_window_when_other_app_is_foreground(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _FakeWindow(10)
    context = SimpleNamespace(window=window, window_manager=SimpleNamespace(windows=[window]))
    kernel32 = _FakeCursorKernel32(process_id=200, thread_id=300)
    monkeypatch.setattr(backend_cursor_windows, "IS_WINDOWS", True)
    monkeypatch.setattr(backend_cursor_windows, "_get_kernel32", lambda: kernel32)
    backend_cursor_windows.clear_all_windows_native_window_contexts()

    # Bind Blender window while Blender is foreground.
    monkeypatch.setattr(backend_cursor_windows, "_get_user32", lambda: _FakeCursorUser32(hwnd=100))
    assert backend_cursor_windows.prepare_windows_native_window_context(context) == 100

    # Explorer is now foreground (hwnd=999, pid=999) while cursor drags over bound Blender window (100).
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_user32",
        lambda: _make_inactive_cursor_user32(
            foreground_hwnd=999,
            hovered_hwnd=100,
            process_hwnds=frozenset({100, 200}),
        ),
    )
    assert backend_cursor_windows.current_window_cursor_point(context, allow_inactive_hovered=True) == (120.0, 569.0)

    # Even when WindowFromPoint hits a foreign drag-image overlay (hovered_hwnd=999),
    # the bound Blender HWND still resolves client coordinates inside its client rect.
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_user32",
        lambda: _make_inactive_cursor_user32(
            foreground_hwnd=999,
            hovered_hwnd=999,
            process_hwnds=frozenset({100, 200}),
        ),
    )
    assert backend_cursor_windows.current_window_cursor_point(context, allow_inactive_hovered=True) == (120.0, 569.0)

    # Cursor over a DIFFERENT Blender window (hwnd=200) must be rejected.
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_user32",
        lambda: _make_inactive_cursor_user32(
            foreground_hwnd=999,
            hovered_hwnd=200,
            process_hwnds=frozenset({100, 200}),
        ),
    )
    assert backend_cursor_windows.current_window_cursor_point(context, allow_inactive_hovered=True) is None

    # Default foreground-only path preserves existing None behavior when Explorer is foreground.
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_user32",
        lambda: _make_inactive_cursor_user32(
            foreground_hwnd=999,
            hovered_hwnd=100,
            process_hwnds=frozenset({100, 200}),
        ),
    )
    assert backend_cursor_windows.current_window_cursor_point(context) is None


def test_windows_inactive_hovered_cursor_point_resolves_sole_unbound_window_and_rejects_ambiguous_or_outside(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win_a = _FakeWindow(10)
    win_b = _FakeWindow(20)
    sole_context = SimpleNamespace(window=win_a, window_manager=SimpleNamespace(windows=[win_a]))
    multi_context = SimpleNamespace(window=win_a, window_manager=SimpleNamespace(windows=[win_a, win_b]))
    monkeypatch.setattr(backend_cursor_windows, "IS_WINDOWS", True)
    monkeypatch.setattr(
        backend_cursor_windows, "_get_kernel32", lambda: _FakeCursorKernel32(process_id=200, thread_id=300)
    )
    backend_cursor_windows.clear_all_windows_native_window_contexts()

    # Unbound sole Blender window (e.g. after WINDOW_DEACTIVATE when user clicked Explorer):
    # hovering Blender resolves coordinates cleanly.
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_user32",
        lambda: _make_inactive_cursor_user32(
            foreground_hwnd=999,
            hovered_hwnd=100,
            process_hwnds=frozenset({100}),
        ),
    )
    assert backend_cursor_windows.current_window_cursor_point(sole_context, allow_inactive_hovered=True) == (
        120.0,
        569.0,
    )

    # Multiple unbound Blender windows must not guess which Blender window owns hovered HWND.
    assert backend_cursor_windows.current_window_cursor_point(multi_context, allow_inactive_hovered=True) is None

    # Cursor outside client rect (e.g. title bar or another screen) returns None.
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_user32",
        lambda: _make_inactive_cursor_user32(
            foreground_hwnd=999,
            hovered_hwnd=100,
            process_hwnds=frozenset({100}),
            client_x=-5,
            client_y=30,
        ),
    )
    assert backend_cursor_windows.current_window_cursor_point(sole_context, allow_inactive_hovered=True) is None

    # Unbound window when cursor is not over Blender returns None.
    monkeypatch.setattr(
        backend_cursor_windows,
        "_get_user32",
        lambda: _make_inactive_cursor_user32(
            foreground_hwnd=999,
            hovered_hwnd=999,
            process_hwnds=frozenset({100}),
        ),
    )
    assert backend_cursor_windows.current_window_cursor_point(sole_context, allow_inactive_hovered=True) is None
