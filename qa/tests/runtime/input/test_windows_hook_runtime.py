from __future__ import annotations

from ctypes import c_void_p

import pytest

from nexus_web.runtime.input.ime.platform.windows import hook_runtime
from nexus_web.runtime.input.ime.platform.windows.handle_values import handle_pointer, positive_handle_value
from nexus_web.runtime.input.ime.platform.windows.hook_runtime import (
    CROSS_CHANNEL_DEDUP_WINDOW_MS,
    DEDUP_ENTRY_TTL_MS,
    HookRuntime,
)


class _Clock:
    def __init__(self) -> None:
        self.now = 10.0

    def monotonic(self) -> float:
        return self.now


def _new_hook(delivered: list[tuple[int, int, int, int]]) -> HookRuntime:
    hook = HookRuntime()
    hook._hwnd = 500

    def on_message(hwnd: int, msg: int, wparam: int, lparam: int) -> None:
        delivered.append((hwnd, msg, wparam, lparam))

    hook._on_message = on_message
    return hook


def test_handle_values_accept_only_positive_integer_handles() -> None:
    assert positive_handle_value(12) == 12
    assert positive_handle_value(c_void_p(34)) == 34
    assert positive_handle_value(0) is None
    assert positive_handle_value(c_void_p()) is None
    assert positive_handle_value(-1) is None
    assert positive_handle_value(True) is None
    assert positive_handle_value("12") is None

    pointer = handle_pointer(c_void_p(56))

    assert pointer is not None
    assert pointer.value == 56
    assert handle_pointer(0) is None


def test_hook_dedups_getmsg_echo_after_callwnd_within_cross_channel_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _Clock()
    monkeypatch.setattr(hook_runtime.time, "monotonic", clock.monotonic)
    delivered: list[tuple[int, int, int, int]] = []
    hook = _new_hook(delivered)

    hook._dispatch_message(source="callwnd", hwnd=500, msg=1, wparam=2, lparam=3)
    clock.now += (CROSS_CHANNEL_DEDUP_WINDOW_MS - 1.0) / 1000.0
    hook._dispatch_message(source="getmsg", hwnd=500, msg=1, wparam=2, lparam=3)

    assert delivered == [(500, 1, 2, 3)]
    assert list(hook._callwnd_unmatched) == []


def test_hook_does_not_dedup_getmsg_after_cross_channel_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _Clock()
    monkeypatch.setattr(hook_runtime.time, "monotonic", clock.monotonic)
    delivered: list[tuple[int, int, int, int]] = []
    hook = _new_hook(delivered)

    hook._dispatch_message(source="callwnd", hwnd=500, msg=1, wparam=2, lparam=3)
    clock.now += (CROSS_CHANNEL_DEDUP_WINDOW_MS + 1.0) / 1000.0
    hook._dispatch_message(source="getmsg", hwnd=500, msg=1, wparam=2, lparam=3)

    assert delivered == [(500, 1, 2, 3), (500, 1, 2, 3)]
    assert len(hook._callwnd_unmatched) == 1


def test_hook_dedup_uses_full_message_key(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock()
    monkeypatch.setattr(hook_runtime.time, "monotonic", clock.monotonic)
    delivered: list[tuple[int, int, int, int]] = []
    hook = _new_hook(delivered)

    hook._dispatch_message(source="callwnd", hwnd=500, msg=1, wparam=2, lparam=3)
    hook._dispatch_message(source="getmsg", hwnd=500, msg=1, wparam=2, lparam=4)

    assert delivered == [(500, 1, 2, 3), (500, 1, 2, 4)]
    assert len(hook._callwnd_unmatched) == 1


def test_hook_evicts_expired_unmatched_callwnd_messages(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = _Clock()
    monkeypatch.setattr(hook_runtime.time, "monotonic", clock.monotonic)
    delivered: list[tuple[int, int, int, int]] = []
    hook = _new_hook(delivered)

    hook._dispatch_message(source="callwnd", hwnd=500, msg=1, wparam=2, lparam=3)
    clock.now += (DEDUP_ENTRY_TTL_MS + 1.0) / 1000.0
    hook._dispatch_message(source="getmsg", hwnd=500, msg=9, wparam=9, lparam=9)

    assert delivered == [(500, 1, 2, 3), (500, 9, 9, 9)]
    assert list(hook._callwnd_unmatched) == []


def test_hook_clears_dedup_state_when_target_identity_changes() -> None:
    delivered: list[tuple[int, int, int, int]] = []
    hook = _new_hook(delivered)
    hook._callwnd_unmatched.append(((500, 1, 2, 3), 10.0))

    hook._set_target_state(hwnd=500, thread_id=11, owner_pid=22)
    hook._set_target_state(hwnd=501, thread_id=11, owner_pid=22)

    assert list(hook._callwnd_unmatched) == []


def test_hook_uninstall_clears_dedup_state() -> None:
    delivered: list[tuple[int, int, int, int]] = []
    hook = _new_hook(delivered)
    hook._callwnd_unmatched.append(((500, 1, 2, 3), 10.0))

    hook.uninstall()

    assert list(hook._callwnd_unmatched) == []
