from __future__ import annotations

from dataclasses import dataclass, field

import pytest

from nexus_web.runtime.input.ime.platform.macos import _tic_document
from nexus_web.runtime.input.ime.platform.macos._tic_runtime import _NS_NOT_FOUND
from nexus_web.runtime.input.ime.platform.macos.platform_api import NSRange
from nexus_web.runtime.input.ime.platform.macos.session_state import CompositionPhase
from nexus_web.runtime.input.ime.platform.protocols import IMECompositionRect, IMETextDocumentSnapshot
from qa.tests.runtime.input._ime_fixtures import _snapshot


def _range(location: int, length: int) -> NSRange:
    return NSRange(location, length)


@dataclass(slots=True)
class _Callbacks:
    cursor_pos: int = 0

    def get_cursor_pos(self) -> int:
        return self.cursor_pos


@dataclass(slots=True)
class _Session:
    composition_phase: CompositionPhase = CompositionPhase.IDLE
    composition_len: int = 0
    callbacks: _Callbacks = field(default_factory=_Callbacks)
    marked_text_ptr: int = 0


class _Document:
    def __init__(self, snapshot: IMETextDocumentSnapshot) -> None:
        self.snapshot = snapshot
        self.apply_call: tuple[str, int, int, int, int] | None = None
        self.replace_call: tuple[int, int, str, int | None, int | None] | None = None
        self.selection_call: tuple[int, int] | None = None

    def ime_get_text_snapshot(self) -> IMETextDocumentSnapshot:
        return self.snapshot

    def ime_get_range_rect(self, *, start: int, end: int) -> IMECompositionRect | None:
        del start, end
        return None

    def ime_set_selection(
        self,
        *,
        start: int,
        end: int,
        refresh_ime_position: bool = True,
    ) -> IMETextDocumentSnapshot:
        del refresh_ime_position
        self.selection_call = (start, end)
        self.snapshot = _snapshot(
            text=self.snapshot.text,
            selection_start=start,
            selection_end=end,
            composition_start=self.snapshot.composition_start,
            composition_end=self.snapshot.composition_end,
        )
        return self.snapshot

    def ime_replace_text_range(
        self,
        *,
        start: int,
        end: int,
        text: str,
        selection_start: int | None = None,
        selection_end: int | None = None,
        refresh_ime_position: bool = True,
    ) -> IMETextDocumentSnapshot:
        del refresh_ime_position
        self.replace_call = (start, end, text, selection_start, selection_end)
        cursor = start + len(text)
        self.snapshot = _snapshot(
            text=self.snapshot.text[:start] + text + self.snapshot.text[end:],
            selection_start=cursor if selection_start is None else selection_start,
            selection_end=cursor if selection_end is None else selection_end,
            composition_start=-1,
            composition_end=-1,
        )
        return self.snapshot

    def ime_apply_composition(
        self,
        *,
        text: str,
        replace_start: int,
        replace_end: int,
        selection_start: int,
        selection_end: int,
        refresh_ime_position: bool = True,
    ) -> IMETextDocumentSnapshot:
        del refresh_ime_position
        self.apply_call = (text, replace_start, replace_end, selection_start, selection_end)
        self.snapshot = _snapshot(
            text=self.snapshot.text[:replace_start] + text + self.snapshot.text[replace_end:],
            selection_start=selection_start,
            selection_end=selection_end,
            composition_start=replace_start,
            composition_end=replace_start + len(text),
        )
        return self.snapshot


def test_macos_snapshot_helpers_normalize_selection_and_marked_range() -> None:
    snapshot = _snapshot(text="abcd", selection_start=9, selection_end=1, composition_start=2, composition_end=9)

    assert _tic_document._snapshot_selection_bounds(snapshot) == (1, 4)
    assert _tic_document._snapshot_marked_range(snapshot) == (2, 2)
    assert _tic_document._snapshot_text_for_range(snapshot, start=-2, end=3) == "abc"
    assert _tic_document._snapshot_text_for_range(snapshot, start=3, end=1) == ""


def test_macos_replacement_range_prefers_marked_range_then_selection() -> None:
    marked = _snapshot(text="abcdef", selection_start=1, selection_end=3, composition_start=2, composition_end=5)
    idle = _snapshot(text="abcdef", selection_start=5, selection_end=1)

    assert _tic_document._resolve_document_replacement_range(marked, _range(_NS_NOT_FOUND, 0)) == (2, 5)
    assert _tic_document._resolve_document_replacement_range(idle, _range(_NS_NOT_FOUND, 0)) == (1, 5)
    assert _tic_document._resolve_document_replacement_range(idle, _range(4, 99)) == (4, 6)


def test_macos_marked_selection_range_is_relative_to_marked_text() -> None:
    assert _tic_document._resolve_marked_selection_range(
        marked_start=10,
        text="compose",
        selected_range=_range(2, 3),
    ) == (12, 15)
    assert _tic_document._resolve_marked_selection_range(
        marked_start=10,
        text="compose",
        selected_range=_range(_NS_NOT_FOUND, 0),
    ) == (17, 17)
    assert _tic_document._resolve_marked_selection_range(
        marked_start=10,
        text="compose",
        selected_range=_range(99, 3),
    ) == (17, 17)


def test_macos_active_ranges_use_document_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    document = _Document(
        _snapshot(text="nihao", selection_start=4, selection_end=2, composition_start=1, composition_end=5)
    )
    session = _Session(composition_phase=CompositionPhase.COMPOSING)
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)
    monkeypatch.setattr(_tic_document, "_active_session_or_none", lambda: session)

    assert _tic_document._active_marked_range() == (1, 4)
    assert _tic_document._active_selected_range() == (2, 2)


@pytest.mark.parametrize(("text", "native_marker"), (("ni", 1), ("", 1), ("😀", 2)))
def test_macos_active_selected_range_keeps_composing_zero_selection_query_alive(
    monkeypatch: pytest.MonkeyPatch,
    text: str,
    native_marker: int,
) -> None:
    document = _Document(
        _snapshot(text=text, selection_start=0, selection_end=0, composition_start=0, composition_end=len(text))
    )
    session = _Session(composition_phase=CompositionPhase.COMPOSING)
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)
    monkeypatch.setattr(_tic_document, "_active_session_or_none", lambda: session)

    assert _tic_document._active_selected_range() == (native_marker, 0)


def test_macos_active_ranges_fallback_to_session_cursor(monkeypatch: pytest.MonkeyPatch) -> None:
    session = _Session(
        composition_phase=CompositionPhase.COMPOSING,
        composition_len=3,
        callbacks=_Callbacks(cursor_pos=5),
    )
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: None)
    monkeypatch.setattr(_tic_document, "_active_session_or_none", lambda: session)

    assert _tic_document._active_marked_range() == (2, 3)
    assert _tic_document._active_selected_range() == (5, 0)


def test_macos_apply_marked_text_routes_document_composition(monkeypatch: pytest.MonkeyPatch) -> None:
    document = _Document(_snapshot(text="abef", selection_start=2, selection_end=2))
    session = _Session()
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)
    monkeypatch.setattr(_tic_document, "_active_session_or_none", lambda: session)

    applied = _tic_document._apply_marked_text_via_document(
        text="cd",
        selected_range=_range(1, 1),
        replacement_range=_range(2, 0),
    )

    assert applied is True
    assert document.apply_call == ("cd", 2, 2, 3, 4)
    assert document.snapshot.text == "abcdef"
    assert session.composition_phase is CompositionPhase.COMPOSING
    assert session.composition_len == 2


def test_macos_insert_text_replaces_existing_marked_range(monkeypatch: pytest.MonkeyPatch) -> None:
    document = _Document(
        _snapshot(text="nihao", selection_start=5, selection_end=5, composition_start=0, composition_end=5)
    )
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)

    applied = _tic_document._apply_insert_text_via_document(text="你", replacement_range=_range(_NS_NOT_FOUND, 0))

    assert applied is True
    assert document.replace_call == (0, 5, "你", 1, 1)
    assert document.snapshot.text == "你"


def test_macos_clear_marked_tracking_preserves_text_and_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    document = _Document(
        _snapshot(text="nihao", selection_start=2, selection_end=4, composition_start=0, composition_end=5)
    )
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)

    cleared = _tic_document._clear_marked_tracking_via_document()

    assert cleared is True
    assert document.replace_call == (0, 5, "nihao", 2, 4)
    assert document.snapshot.text == "nihao"


@pytest.mark.parametrize("prefix", ("a", "中", "😀", "𠀀"))
def test_macos_native_ranges_round_trip_through_document(monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    units = len(prefix.encode("utf-16-le")) // 2
    document = _Document(_snapshot(text=""))
    session = _Session()
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)
    monkeypatch.setattr(_tic_document, "_active_session_or_none", lambda: session)

    assert _tic_document._apply_marked_text_via_document(
        text=prefix + "ab", selected_range=_range(units + 2, 0), replacement_range=None
    )
    assert document.apply_call == (prefix + "ab", 0, 0, 3, 3)
    assert _tic_document._active_selected_range() == (units + 2, 0)
    assert _tic_document._active_marked_range() == (0, units + 2)
    assert _tic_document._active_attributed_substring(location=units, length=1) == ("a", (units, 1))
    assert _tic_document._active_attributed_substring(location=0, length=units) == (prefix, (0, units))

    # Native replacement after the supplementary character must replace a, not b.
    assert _tic_document._apply_marked_text_via_document(
        text="X", selected_range=_range(0, 1), replacement_range=_range(units, 1)
    )
    assert document.snapshot.text == prefix + "Xb"
    assert document.apply_call == ("X", 1, 2, 1, 2)
    assert _tic_document._active_selected_range() == (units, 1)
    assert _tic_document._active_marked_range() == (units, 1)
    assert _tic_document._clear_marked_tracking_via_document()
    assert document.replace_call == (1, 2, "X", 1, 2)

    assert _tic_document._apply_insert_text_via_document(text=prefix, replacement_range=_range(units, 1))
    assert document.snapshot.text == prefix + prefix + "b"
    assert _tic_document._active_selected_range() == (units * 2, 0)
    assert _tic_document._active_marked_range() == (_NS_NOT_FOUND, 0)


@pytest.mark.parametrize(
    ("location", "length", "expected"),
    ((0, 1, ("😀", (0, 2))), (1, 1, ("😀", (0, 2))), (1, 0, ("", (0, 0))), (2, 99, ("a", (2, 1)))),
)
def test_macos_substring_never_splits_a_surrogate_pair(
    monkeypatch: pytest.MonkeyPatch, location: int, length: int, expected: tuple[str, tuple[int, int]]
) -> None:
    document = _Document(_snapshot(text="😀a"))
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)
    assert _tic_document._active_attributed_substring(location=location, length=length) == expected


def test_macos_marked_selection_converts_relative_supplementary_range() -> None:
    assert _tic_document._resolve_marked_selection_range(marked_start=5, text="😀𠀀a", selected_range=_range(2, 2)) == (
        6,
        7,
    )
    assert _tic_document._resolve_marked_selection_range(
        marked_start=5, text="😀𠀀a", selected_range=_range(_NS_NOT_FOUND, 0)
    ) == (8, 8)


@pytest.mark.parametrize("has_query_port", (False, True))
def test_macos_character_query_returns_native_offset(monkeypatch: pytest.MonkeyPatch, has_query_port: bool) -> None:
    from nexus_web.runtime.input.ime.platform.common.callback_ports import CallbackPorts
    from nexus_web.runtime.input.ime.platform.macos import _tic_objc_values
    from nexus_web.runtime.input.ime.platform.macos.session_state import MacOSIMESessionState

    class QueryDocument(_Document):
        def ime_get_query_region_origin(self) -> tuple[float, float]:
            return (0, 0)

        def ime_get_query_drag_offset(self) -> tuple[float, float]:
            return (0, 0)

        def ime_get_character_index_for_local_point(self, *, x: float, y: float) -> int:
            return 2

    snapshot = _snapshot(text="😀𠀀a", selection_start=3, selection_end=3)
    document = QueryDocument(snapshot) if has_query_port else _Document(snapshot)
    session = MacOSIMESessionState.create(
        widget=document, callbacks=CallbackPorts(), blender_window_ptr=0, ns_window_ptr=0, view_ptr=0
    )
    monkeypatch.setattr(_tic_objc_values, "_active_session_or_none", lambda: session)
    monkeypatch.setattr(_tic_objc_values, "_active_widget", lambda: document)
    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)

    def screen_to_window_pixels(x: float, y: float, *, ns_window_ptr: int) -> tuple[float, float]:
        return (x, y)

    monkeypatch.setattr(_tic_objc_values, "screen_to_window_pixels", screen_to_window_pixels)
    assert _tic_objc_values._active_character_index_for_screen_point(0, 0) == (4 if has_query_port else 5)
    if has_query_port:
        assert session.last_safe_character_index == 2
    session.character_index_query_depth = 1
    assert _tic_objc_values._active_character_index_for_screen_point(0, 0) == 5


@pytest.mark.parametrize(("location", "length", "expected"), ((2, 1, (1, 2)), (3, 1, (3, 1))))
def test_macos_retained_attributed_text_uses_the_same_native_range(
    monkeypatch: pytest.MonkeyPatch, location: int, length: int, expected: tuple[int, int]
) -> None:
    from nexus_web.runtime.input.ime.platform.macos import _tic_objc_values

    document = _Document(_snapshot(text="前😀ab后", composition_start=1, composition_end=4))
    session = _Session(marked_text_ptr=123)
    calls: list[tuple[int, int]] = []

    def objc_send(*, args: tuple[NSRange], **kwargs: object) -> int:
        native_range = args[0]
        calls.append((int(native_range.location), int(native_range.length)))
        return 456

    monkeypatch.setattr(_tic_document, "_active_widget", lambda: document)
    monkeypatch.setattr(_tic_objc_values, "_active_session_or_none", lambda: session)
    monkeypatch.setattr(_tic_objc_values, "objc_send", objc_send)
    assert _tic_objc_values._active_marked_attributed_substring_for_range(_range(location, length)) == (456, expected)
    assert calls == [(expected[0] - 1, expected[1])]
