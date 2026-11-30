from __future__ import annotations

from collections.abc import Iterator

import pytest

from nexus_web.backend.input.pointer import cursor as web_cursor
from nexus_web.backend.input.pointer import windows as cursor_windows
from nexus_web.runtime.input.cursor import WebCursorIntent, WebCursorType


class _FakeBlenderWindow:
    def __init__(self, pointer: int, events: list[str]) -> None:
        self._pointer = pointer
        self.events = events

    def as_pointer(self) -> int:
        return self._pointer

    def cursor_modal_set(self, cursor: str) -> None:
        self.events.append(f"modal:{cursor}")

    def cursor_modal_restore(self) -> None:
        self.events.append("modal:restore")

    def cursor_set(self, cursor: str) -> None:
        self.events.append(f"cursor:{cursor}")


@pytest.fixture(autouse=True)
def reset_cursor_state() -> Iterator[None]:
    web_cursor._leases.clear()
    cursor_windows._active_web_hwnd = None
    cursor_windows._owned_web_cursor = None
    yield
    web_cursor._leases.clear()
    cursor_windows._active_web_hwnd = None
    cursor_windows._owned_web_cursor = None


def _intent(cursor_type: WebCursorType) -> WebCursorIntent:
    return WebCursorIntent(sequence=1, surface_id="surface", cursor_type=cursor_type)


def _install_window(monkeypatch: pytest.MonkeyPatch, events: list[str]) -> _FakeBlenderWindow:
    window = _FakeBlenderWindow(101, events)

    def resolve_window(pointer: int) -> _FakeBlenderWindow | None:
        return window if pointer == 101 else None

    monkeypatch.setattr(web_cursor, "_resolve_window", resolve_window)
    monkeypatch.setattr(web_cursor, "is_windows", lambda: True)
    monkeypatch.setattr(web_cursor, "is_macos", lambda: False)
    return window


def test_repeated_blender_cursor_requests_are_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    _install_window(monkeypatch, events)

    def set_native(*, kind: str, intent: WebCursorIntent | None = None) -> bool:
        del kind, intent
        events.append("native:apply")
        return True

    monkeypatch.setattr(
        cursor_windows,
        "set_windows_web_cursor",
        set_native,
    )

    assert web_cursor.apply_safe_web_cursor(101)
    assert web_cursor.apply_web_cursor_intent(101, _intent(WebCursorType.POINTER))
    assert web_cursor.apply_safe_web_cursor(101)
    assert events == ["modal:DEFAULT"]


def test_repeated_platform_cursor_requests_are_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    _install_window(monkeypatch, events)

    def set_native(*, kind: str, intent: WebCursorIntent | None = None) -> bool:
        del intent
        events.append(f"native:{kind}")
        return True

    monkeypatch.setattr(cursor_windows, "set_windows_web_cursor", set_native)

    intent = _intent(WebCursorType.NORTHEASTRESIZE)
    assert web_cursor.apply_web_cursor_intent(101, intent)
    assert web_cursor.apply_web_cursor_intent(101, intent)
    assert web_cursor.apply_web_cursor_intent(101, _intent(WebCursorType.NORTHWESTRESIZE))
    assert events == ["modal:DEFAULT", "native:resize_nesw", "native:resize_nwse"]


def test_failed_platform_cursor_request_remains_retryable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    _install_window(monkeypatch, events)
    attempts = 0

    def set_native(*, kind: str, intent: WebCursorIntent | None = None) -> bool:
        nonlocal attempts

        del intent
        attempts += 1
        events.append(f"native:{kind}")
        return attempts == 2

    def release_native() -> bool:
        events.append("native:release")
        return True

    monkeypatch.setattr(cursor_windows, "set_windows_web_cursor", set_native)
    monkeypatch.setattr(cursor_windows, "release_windows_web_cursor", release_native)

    intent = _intent(WebCursorType.NORTHEASTRESIZE)
    assert not web_cursor.apply_web_cursor_intent(101, intent)
    assert web_cursor.apply_web_cursor_intent(101, intent)
    assert events == [
        "modal:DEFAULT",
        "native:resize_nesw",
        "native:release",
        "cursor:DEFAULT",
        "native:resize_nesw",
    ]


def test_crosshair_is_visible_only_for_explicit_cef_crosshair(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    _install_window(monkeypatch, events)

    assert web_cursor.apply_web_cursor_intent(101, _intent(WebCursorType.CROSS))
    assert events == ["modal:DEFAULT", "cursor:CROSSHAIR"]


def test_windows_native_cursor_lease_releases_before_blender_cursor_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    _install_window(monkeypatch, events)

    def set_native(*, kind: str, intent: WebCursorIntent | None = None) -> bool:
        del intent
        events.append(f"native:{kind}")
        return True

    def release_native() -> bool:
        events.append("native:release")
        return True

    monkeypatch.setattr(
        cursor_windows,
        "set_windows_web_cursor",
        set_native,
    )
    monkeypatch.setattr(
        cursor_windows,
        "release_windows_web_cursor",
        release_native,
    )

    assert web_cursor.apply_web_cursor_intent(101, _intent(WebCursorType.NORTHEASTRESIZE))
    assert web_cursor.apply_web_cursor_intent(101, _intent(WebCursorType.HAND))

    assert events == [
        "modal:DEFAULT",
        "native:resize_nesw",
        "native:release",
        "cursor:DEFAULT",
        "cursor:HAND_POINT",
    ]


def test_failed_native_release_keeps_lease_until_a_safe_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    _install_window(monkeypatch, events)

    def set_native(*, kind: str, intent: WebCursorIntent | None = None) -> bool:
        del kind, intent
        return True

    monkeypatch.setattr(cursor_windows, "set_windows_web_cursor", set_native)
    release_succeeds = False

    def release() -> bool:
        events.append("native:release")
        return release_succeeds

    monkeypatch.setattr(cursor_windows, "release_windows_web_cursor", release)
    assert web_cursor.apply_web_cursor_intent(101, _intent(WebCursorType.HELP))

    web_cursor.release_web_cursor(101, safe_default=True)
    assert 101 in web_cursor._leases
    assert "modal:restore" not in events

    release_succeeds = True
    web_cursor.release_web_cursor(101, safe_default=True)
    assert 101 not in web_cursor._leases
    assert events[-2:] == ["modal:restore", "cursor:DEFAULT"]


def test_windows_owned_cursor_is_destroyed_only_after_native_detach(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    destroyed: list[int] = []
    release_succeeds = False

    def apply_native(_hwnd: int, _handle: int) -> bool:
        return True

    def release_native() -> bool:
        return release_succeeds

    monkeypatch.setattr(cursor_windows, "_apply_native_cursor_lease", apply_native)
    monkeypatch.setattr(cursor_windows, "_release_native_cursor_lease", release_native)
    monkeypatch.setattr(cursor_windows, "_destroy_windows_cursor", destroyed.append)

    assert cursor_windows._set_active_windows_cursor(500, 700, owned=True)
    assert not cursor_windows.release_windows_web_cursor()
    assert destroyed == []
    assert cursor_windows._owned_web_cursor == 700

    release_succeeds = True
    assert cursor_windows.release_windows_web_cursor()
    assert destroyed == [700]
    assert cursor_windows._owned_web_cursor is None
