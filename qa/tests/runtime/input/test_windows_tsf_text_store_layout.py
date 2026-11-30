from __future__ import annotations

import ctypes
from collections.abc import Callable
from ctypes import c_void_p, wintypes
from typing import cast

import pytest

from nexus_web.runtime.input.ime.platform.protocols import IMETextDocumentSnapshot
from nexus_web.runtime.input.ime.platform.windows import tsf_text_store_layout
from nexus_web.runtime.input.ime.platform.windows.platform_api import POINT, RECT
from nexus_web.runtime.input.ime.platform.windows.tsf_bridge import LayoutState, TSFLayoutBridge
from nexus_web.runtime.input.ime.platform.windows.tsf_text_store import TextStoreACPBridge
from nexus_web.runtime.input.ime.platform.windows.tsf_types import (
    GXFPF_NEAREST,
    GXFPF_ROUND_NEAREST,
    S_OK,
    TS_E_INVALIDPOINT,
    TS_E_NOLAYOUT,
    TS_LF_READ,
    TS_VIEW_COOKIE,
    hresult,
)


class _FakeOwner:
    def get_active_anchor_range(self, *, snapshot: IMETextDocumentSnapshot) -> tuple[int, int]:
        return (
            min(snapshot.selection_start, snapshot.selection_end),
            max(snapshot.selection_start, snapshot.selection_end),
        )


def _new_text_store(
    *,
    view_screen_rect: tuple[int, int, int, int] | None,
    text_screen_rect: tuple[int, int, int, int] | None,
    snapshot: IMETextDocumentSnapshot | None = None,
    range_rect_provider: Callable[[int, int], tuple[int, int, int, int] | None] | None = None,
) -> TextStoreACPBridge:
    layout = LayoutState(
        view_screen_rect=view_screen_rect,
        text_screen_rect=text_screen_rect,
        snapshot=snapshot
        or IMETextDocumentSnapshot(
            text="",
            selection_start=0,
            selection_end=0,
            composition_start=-1,
            composition_end=-1,
        ),
        range_rect_provider=range_rect_provider,
    )
    store = TextStoreACPBridge(layout, cast(TSFLayoutBridge, _FakeOwner()))
    store._lock_flags = TS_LF_READ
    return store


def _rect_pointer(rect: RECT) -> c_void_p:
    return ctypes.cast(ctypes.pointer(rect), c_void_p)


def _rect_tuple(rect: RECT) -> tuple[int, int, int, int]:
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def test_get_text_ext_without_text_rect_does_not_fallback_to_window_rect() -> None:
    store = _new_text_store(
        view_screen_rect=(10, 20, 300, 400),
        text_screen_rect=None,
    )
    rect = RECT()
    clipped = wintypes.BOOL()

    result = store._get_text_ext(
        c_void_p(),
        TS_VIEW_COOKIE,
        0,
        0,
        _rect_pointer(rect),
        ctypes.cast(ctypes.pointer(clipped), c_void_p),
    )

    assert result == hresult(TS_E_NOLAYOUT)
    assert _rect_tuple(rect) == (0, 0, 0, 0)


def test_get_text_ext_uses_text_rect_when_available() -> None:
    store = _new_text_store(
        view_screen_rect=(10, 20, 300, 400),
        text_screen_rect=(50, 60, 51, 80),
    )
    rect = RECT()
    clipped = wintypes.BOOL()

    result = store._get_text_ext(
        c_void_p(),
        TS_VIEW_COOKIE,
        0,
        0,
        _rect_pointer(rect),
        ctypes.cast(ctypes.pointer(clipped), c_void_p),
    )

    assert result == hresult(S_OK)
    assert _rect_tuple(rect) == (60, 60, 61, 80)
    assert bool(clipped.value) is False


def test_get_text_ext_does_not_use_caret_rect_for_unrelated_range() -> None:
    store = _new_text_store(
        view_screen_rect=(10, 20, 300, 400),
        text_screen_rect=(50, 60, 51, 80),
        snapshot=IMETextDocumentSnapshot(
            text="abcdef",
            selection_start=6,
            selection_end=6,
            composition_start=-1,
            composition_end=-1,
        ),
    )
    rect = RECT()

    result = store._get_text_ext(
        c_void_p(),
        TS_VIEW_COOKIE,
        0,
        1,
        _rect_pointer(rect),
        c_void_p(),
    )

    assert result == hresult(TS_E_NOLAYOUT)
    assert _rect_tuple(rect) == (0, 0, 0, 0)


def test_get_text_ext_does_not_fallback_to_adjacent_active_range() -> None:
    def range_rect(start: int, end: int) -> tuple[int, int, int, int] | None:
        if (start, end) == (2, 4):
            return (120, 60, 140, 80)
        return None

    store = _new_text_store(
        view_screen_rect=(0, 0, 300, 200),
        text_screen_rect=(120, 60, 140, 80),
        snapshot=IMETextDocumentSnapshot(
            text="abcd",
            selection_start=2,
            selection_end=4,
            composition_start=-1,
            composition_end=-1,
        ),
        range_rect_provider=range_rect,
    )
    rect = RECT()

    result = store._get_text_ext(
        c_void_p(),
        TS_VIEW_COOKIE,
        0,
        2,
        _rect_pointer(rect),
        c_void_p(),
    )

    assert result == hresult(TS_E_NOLAYOUT)
    assert _rect_tuple(rect) == (0, 0, 0, 0)


def test_get_text_ext_keeps_collapsed_caret_on_active_range_boundary() -> None:
    def range_rect(start: int, end: int) -> tuple[int, int, int, int] | None:
        if (start, end) == (3, 4):
            return (130, 60, 140, 80)
        return None

    store = _new_text_store(
        view_screen_rect=(0, 0, 300, 200),
        text_screen_rect=(120, 60, 140, 80),
        snapshot=IMETextDocumentSnapshot(
            text="abcd",
            selection_start=2,
            selection_end=4,
            composition_start=-1,
            composition_end=-1,
        ),
        range_rect_provider=range_rect,
    )
    rect = RECT()

    result = store._get_text_ext(
        c_void_p(),
        TS_VIEW_COOKIE,
        4,
        4,
        _rect_pointer(rect),
        c_void_p(),
    )

    assert result == hresult(S_OK)
    assert _rect_tuple(rect) == (150, 60, 151, 80)


def test_get_text_ext_does_not_use_active_range_fallback_for_distant_collapsed_caret() -> None:
    def range_rect(start: int, end: int) -> tuple[int, int, int, int] | None:
        if (start, end) == (2, 4):
            return (120, 60, 140, 80)
        return None

    store = _new_text_store(
        view_screen_rect=(0, 0, 300, 200),
        text_screen_rect=None,
        snapshot=IMETextDocumentSnapshot(
            text="abcdef",
            selection_start=2,
            selection_end=4,
            composition_start=-1,
            composition_end=-1,
        ),
        range_rect_provider=range_rect,
    )
    rect = RECT()

    result = store._get_text_ext(
        c_void_p(),
        TS_VIEW_COOKIE,
        6,
        6,
        _rect_pointer(rect),
        c_void_p(),
    )

    assert result == hresult(TS_E_NOLAYOUT)
    assert _rect_tuple(rect) == (0, 0, 0, 0)


def test_get_acp_from_point_rejects_outside_point_without_nearest() -> None:
    store = _new_text_store(
        view_screen_rect=(0, 0, 300, 200),
        text_screen_rect=(100, 60, 140, 80),
        snapshot=IMETextDocumentSnapshot(
            text="abcd",
            selection_start=2,
            selection_end=4,
            composition_start=-1,
            composition_end=-1,
        ),
    )
    point = tsf_text_store_layout.POINT(200, 70)
    acp = wintypes.LONG()

    result = store._get_acp_from_point(
        c_void_p(),
        TS_VIEW_COOKIE,
        ctypes.cast(ctypes.pointer(point), c_void_p),
        0,
        ctypes.cast(ctypes.pointer(acp), c_void_p),
    )

    assert result == hresult(TS_E_INVALIDPOINT)


def test_get_acp_from_point_resolves_inside_and_nearest_points() -> None:
    store = _new_text_store(
        view_screen_rect=(0, 0, 300, 200),
        text_screen_rect=(100, 60, 140, 80),
        snapshot=IMETextDocumentSnapshot(
            text="abcd",
            selection_start=2,
            selection_end=4,
            composition_start=-1,
            composition_end=-1,
        ),
    )
    inside_left = tsf_text_store_layout.POINT(110, 70)
    outside = tsf_text_store_layout.POINT(200, 70)
    inside_acp = wintypes.LONG()
    outside_acp = wintypes.LONG()

    inside_result = store._get_acp_from_point(
        c_void_p(),
        TS_VIEW_COOKIE,
        ctypes.cast(ctypes.pointer(inside_left), c_void_p),
        GXFPF_ROUND_NEAREST,
        ctypes.cast(ctypes.pointer(inside_acp), c_void_p),
    )
    outside_result = store._get_acp_from_point(
        c_void_p(),
        TS_VIEW_COOKIE,
        ctypes.cast(ctypes.pointer(outside), c_void_p),
        GXFPF_NEAREST,
        ctypes.cast(ctypes.pointer(outside_acp), c_void_p),
    )

    assert inside_result == hresult(S_OK)
    assert inside_acp.value == 2
    assert outside_result == hresult(S_OK)
    assert outside_acp.value == 4


def test_get_screen_ext_uses_view_rect_without_text_rect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tsf_text_store_layout, "get_user32", lambda: None)
    store = _new_text_store(
        view_screen_rect=(10, 20, 300, 400),
        text_screen_rect=None,
    )
    rect = RECT()

    result = store._get_screen_ext(c_void_p(), TS_VIEW_COOKIE, _rect_pointer(rect))

    assert result == hresult(S_OK)
    assert _rect_tuple(rect) == (10, 20, 300, 400)


def test_get_screen_ext_prefers_view_rect_even_when_user32_is_available(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_user32() -> object:
        raise AssertionError("GetScreenExt should not query hwnd client rect when view_screen_rect is present")

    monkeypatch.setattr(tsf_text_store_layout, "get_user32", fail_user32)
    store = _new_text_store(
        view_screen_rect=(30, 40, 330, 440),
        text_screen_rect=(50, 60, 51, 80),
    )
    store._layout.hwnd = 500
    rect = RECT()

    result = store._get_screen_ext(c_void_p(), TS_VIEW_COOKIE, _rect_pointer(rect))

    assert result == hresult(S_OK)
    assert _rect_tuple(rect) == (30, 40, 330, 440)


def test_native_text_extent_and_point_convert_utf16_ranges() -> None:
    requests: list[tuple[int, int]] = []

    def range_rect(start: int, end: int) -> tuple[int, int, int, int]:
        requests.append((start, end))
        return 20, 30, 60, 50

    store = _new_text_store(
        view_screen_rect=None,
        text_screen_rect=None,
        snapshot=IMETextDocumentSnapshot("😀𠀀b", 1, 2, 1, 2),
        range_rect_provider=range_rect,
    )
    rect = RECT()
    assert store._get_text_ext(c_void_p(), TS_VIEW_COOKIE, 2, 4, _rect_pointer(rect), c_void_p()) == S_OK
    assert requests == [(1, 2)]
    point, acp = POINT(55, 40), wintypes.LONG()
    assert (
        store._get_acp_from_point(
            c_void_p(),
            TS_VIEW_COOKIE,
            ctypes.cast(ctypes.pointer(point), c_void_p),
            0,
            ctypes.cast(ctypes.pointer(acp), c_void_p),
        )
        == S_OK
    )
    assert acp.value == 4
