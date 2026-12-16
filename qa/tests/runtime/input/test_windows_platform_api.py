from __future__ import annotations

from ctypes import wintypes
from typing import cast

import pytest

from nexus_web.runtime.input.ime.platform.windows import platform_api


class _FakeKernel32:
    def __init__(self, *, current_pid: int) -> None:
        self._current_pid = current_pid

    def GetCurrentProcessId(self) -> int:
        return self._current_pid


class _FakeUser32:
    def __init__(
        self,
        *,
        foreground_hwnd: int,
        window_pids: dict[int, int],
        screen_offset: tuple[int, int] = (0, 0),
    ) -> None:
        self._foreground_hwnd = foreground_hwnd
        self._window_pids = window_pids
        self._screen_offset = screen_offset

    def GetForegroundWindow(self) -> int:
        return self._foreground_hwnd

    def IsWindow(self, hwnd: int) -> bool:
        return hwnd in self._window_pids

    def GetWindowThreadProcessId(self, hwnd: int, pid_ref: object) -> int:
        pid = self._window_pids.get(hwnd)
        if pid is None:
            return 0
        target = cast(wintypes.DWORD | None, getattr(pid_ref, "_obj", None))
        if target is not None:
            target.value = pid
        return 70

    def GetClientRect(self, hwnd: int, rect_ref: object) -> bool:
        if hwnd not in self._window_pids:
            return False
        rect = cast(wintypes.RECT | None, getattr(rect_ref, "_obj", None))
        if rect is None:
            return False
        rect.left = 0
        rect.top = 0
        rect.right = 640
        rect.bottom = 480
        return True

    def ClientToScreen(self, hwnd: int, point_ref: object) -> bool:
        if hwnd not in self._window_pids:
            return False
        point = cast(wintypes.POINT | None, getattr(point_ref, "_obj", None))
        if point is None:
            return False
        point.x += self._screen_offset[0]
        point.y += self._screen_offset[1]
        return True


def test_resolve_current_process_foreground_hwnd_accepts_owned_window(monkeypatch: pytest.MonkeyPatch) -> None:
    user32 = _FakeUser32(foreground_hwnd=500, window_pids={500: 123})
    kernel32 = _FakeKernel32(current_pid=123)
    monkeypatch.setattr(platform_api, "get_user32", lambda: user32)
    monkeypatch.setattr(platform_api, "get_kernel32", lambda: kernel32)

    assert platform_api.resolve_current_process_foreground_hwnd() == 500


def test_resolve_current_process_foreground_hwnd_rejects_foreign_window(monkeypatch: pytest.MonkeyPatch) -> None:
    user32 = _FakeUser32(foreground_hwnd=500, window_pids={500: 999})
    kernel32 = _FakeKernel32(current_pid=123)
    monkeypatch.setattr(platform_api, "get_user32", lambda: user32)
    monkeypatch.setattr(platform_api, "get_kernel32", lambda: kernel32)

    assert platform_api.resolve_current_process_foreground_hwnd() is None


def test_resolve_current_process_foreground_hwnd_defers_kernel_without_foreground(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user32 = _FakeUser32(foreground_hwnd=0, window_pids={})
    kernel_loads = 0

    def load_kernel32() -> _FakeKernel32:
        nonlocal kernel_loads
        kernel_loads += 1
        return _FakeKernel32(current_pid=123)

    monkeypatch.setattr(platform_api, "get_user32", lambda: user32)
    monkeypatch.setattr(platform_api, "get_kernel32", load_kernel32)

    assert platform_api.resolve_current_process_foreground_hwnd() is None
    assert kernel_loads == 0


def test_resolve_window_screen_rect_maps_client_rect(monkeypatch: pytest.MonkeyPatch) -> None:
    user32 = _FakeUser32(foreground_hwnd=500, window_pids={500: 123}, screen_offset=(10, 20))
    monkeypatch.setattr(platform_api, "get_user32", lambda: user32)

    assert platform_api.resolve_window_screen_rect(500) == (10, 20, 650, 500)


def test_should_finalize_deferred_ascii_on_message_checks_imm32_mode_and_releases_context() -> None:
    import ctypes

    class _FakeImm32:
        def __init__(self, *, is_open: bool, conversion: int) -> None:
            self.is_open = is_open
            self.conversion = conversion
            self.context = object()
            self.release_calls: list[tuple[int, object]] = []

        def ImmGetContext(self, hwnd: int) -> object:
            assert hwnd == 500
            return self.context

        def ImmReleaseContext(self, hwnd: int, context: object) -> bool:
            self.release_calls.append((hwnd, context))
            return True

        def ImmGetOpenStatus(self, context: object) -> bool:
            assert context is self.context
            return self.is_open

        def ImmGetConversionStatus(self, context: object, conv_ref: object, sent_ref: object) -> bool:
            assert context is self.context
            conv = cast(wintypes.DWORD | None, getattr(conv_ref, "_obj", None))
            sent = cast(wintypes.DWORD | None, getattr(sent_ref, "_obj", None))
            assert conv is not None and sent is not None
            conv.value = self.conversion
            sent.value = 0
            return True

    fake_imm = _FakeImm32(is_open=True, conversion=platform_api.IME_CMODE_NATIVE)
    imm_dll = cast(ctypes.CDLL, fake_imm)

    assert platform_api.should_finalize_deferred_ascii_on_message(
        imm_dll, hwnd=500, msg=platform_api.WM_CHAR, wparam=97
    )
    assert platform_api.should_finalize_deferred_ascii_on_message(
        imm_dll, hwnd=500, msg=platform_api.WM_INPUTLANGCHANGE, wparam=0
    )
    assert not platform_api.should_finalize_deferred_ascii_on_message(
        imm_dll, hwnd=500, msg=platform_api.WM_IME_NOTIFY, wparam=platform_api.IMN_SETCONVERSIONMODE
    )

    fake_imm.conversion = 0
    assert platform_api.should_finalize_deferred_ascii_on_message(
        imm_dll, hwnd=500, msg=platform_api.WM_IME_NOTIFY, wparam=platform_api.IMN_SETCONVERSIONMODE
    )

    fake_imm.conversion = platform_api.IME_CMODE_NATIVE
    fake_imm.is_open = False
    assert platform_api.should_finalize_deferred_ascii_on_message(
        imm_dll, hwnd=500, msg=platform_api.WM_IME_NOTIFY, wparam=platform_api.IMN_SETOPENSTATUS
    )
    assert len(fake_imm.release_calls) == 3
