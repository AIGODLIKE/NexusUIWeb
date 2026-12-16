from __future__ import annotations

import ctypes
from ctypes import c_void_p, wintypes
from dataclasses import dataclass, replace
from typing import cast

import pytest

from nexus_web.runtime.input.ime.platform.protocols import IMETextDocumentPort, IMETextDocumentSnapshot
from nexus_web.runtime.input.ime.platform.windows import tsf_bridge_composition, tsf_text_store
from nexus_web.runtime.input.ime.platform.windows.tsf_bridge import TSFLayoutBridge, _LayoutState
from nexus_web.runtime.input.ime.platform.windows.tsf_text_store import TextStoreACPBridge
from nexus_web.runtime.input.ime.platform.windows.tsf_text_store_state import _BufferedDocumentUpdate
from nexus_web.runtime.input.ime.platform.windows.tsf_types import (
    E_INVALIDARG,
    S_OK,
    TS_AE_END,
    TS_AS_TEXT_CHANGE,
    TS_IAS_QUERYONLY,
    TS_LF_READ,
    TS_LF_READWRITE,
    TS_RUNINFO,
    TS_SELECTION_ACP,
    TS_SELECTIONSTYLE,
    TS_TEXTCHANGE,
    hresult,
)


class _FakeOwner:
    def __init__(self) -> None:
        self.is_composing = False
        self.composition_range: tuple[int, int] | None = None
        self.buffered: list[tuple[str, int]] = []

    def resolve_text_store_write_range(
        self,
        *,
        start: int,
        end: int,
        text: str,
        snapshot: IMETextDocumentSnapshot,
    ) -> tuple[int, int, str]:
        del text, snapshot
        return start, end, "direct"

    def on_text_store_text_buffered(
        self,
        *,
        snapshot: IMETextDocumentSnapshot,
        text: str,
        start: int,
    ) -> None:
        del snapshot
        self.buffered.append((text, start))

    def get_active_anchor_range(self, *, snapshot: IMETextDocumentSnapshot) -> tuple[int, int]:
        return snapshot.selection_start, snapshot.selection_end


class _RecordingDocument:
    def __init__(self, snapshot: IMETextDocumentSnapshot) -> None:
        self.snapshot = snapshot
        self.events: list[str] = []
        self.selection_call: tuple[int, int, bool] | None = None
        self.replace_call: tuple[int, int, str, int | None, int | None, bool] | None = None
        self.composition_call: tuple[str, int, int, int, int, bool] | None = None

    def ime_get_text_snapshot(self) -> IMETextDocumentSnapshot:
        return self.snapshot

    def ime_get_range_rect(self, *, start: int, end: int) -> None:
        del start, end
        return None

    def ime_set_selection(
        self,
        *,
        start: int,
        end: int,
        refresh_ime_position: bool = True,
    ) -> IMETextDocumentSnapshot:
        self.events.append("selection")
        self.selection_call = (start, end, refresh_ime_position)
        self.snapshot = IMETextDocumentSnapshot(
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
        self.events.append("replace")
        self.replace_call = (start, end, text, selection_start, selection_end, refresh_ime_position)
        next_text = self.snapshot.text[:start] + text + self.snapshot.text[end:]
        default_selection = start + len(text)
        self.snapshot = IMETextDocumentSnapshot(
            text=next_text,
            selection_start=default_selection if selection_start is None else selection_start,
            selection_end=default_selection if selection_end is None else selection_end,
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
        self.events.append("composition")
        self.composition_call = (text, replace_start, replace_end, selection_start, selection_end, refresh_ime_position)
        next_text = self.snapshot.text[:replace_start] + text + self.snapshot.text[replace_end:]
        self.snapshot = IMETextDocumentSnapshot(
            text=next_text,
            selection_start=selection_start,
            selection_end=selection_end,
            composition_start=replace_start,
            composition_end=replace_start + len(text),
        )
        return self.snapshot


@dataclass(frozen=True, slots=True)
class _GetTextArgs:
    pch_plain: c_void_p
    cch_plain_req: int
    pcch_plain_ret: c_void_p
    prg_run_info: c_void_p
    c_run_info_req: int
    pc_run_info_ret: c_void_p
    pacp_next: c_void_p
    keepalive: tuple[object, ...]


def _new_text_store(
    *,
    snapshot: IMETextDocumentSnapshot | None = None,
    document: IMETextDocumentPort | None = None,
    owner: _FakeOwner | None = None,
) -> TextStoreACPBridge:
    initial_snapshot = snapshot or IMETextDocumentSnapshot(
        text="你好",
        selection_start=0,
        selection_end=0,
        composition_start=-1,
        composition_end=-1,
    )
    layout = _LayoutState(
        snapshot=initial_snapshot,
        document=document or cast(IMETextDocumentPort, object()),
    )
    store = TextStoreACPBridge(layout, cast(TSFLayoutBridge, owner or _FakeOwner()))
    store._lock_flags = TS_LF_READ
    return store


def _valid_get_text_args() -> _GetTextArgs:
    plain = ctypes.create_unicode_buffer(2)
    plain_ret = wintypes.DWORD()
    run_info = TS_RUNINFO()
    run_ret = wintypes.DWORD()
    next_acp = wintypes.LONG()
    return _GetTextArgs(
        pch_plain=ctypes.cast(plain, c_void_p),
        cch_plain_req=2,
        pcch_plain_ret=ctypes.cast(ctypes.pointer(plain_ret), c_void_p),
        prg_run_info=ctypes.cast(ctypes.pointer(run_info), c_void_p),
        c_run_info_req=1,
        pc_run_info_ret=ctypes.cast(ctypes.pointer(run_ret), c_void_p),
        pacp_next=ctypes.cast(ctypes.pointer(next_acp), c_void_p),
        keepalive=(plain, plain_ret, run_info, run_ret, next_acp),
    )


def _call_get_text(store: TextStoreACPBridge, args: _GetTextArgs) -> int:
    return store._get_text(
        c_void_p(),
        0,
        -1,
        args.pch_plain,
        args.cch_plain_req,
        args.pcch_plain_ret,
        args.prg_run_info,
        args.c_run_info_req,
        args.pc_run_info_ret,
        args.pacp_next,
    )


def test_get_text_accepts_valid_buffers() -> None:
    assert _call_get_text(_new_text_store(), _valid_get_text_args()) == hresult(S_OK)


@pytest.mark.parametrize(
    "args",
    (
        replace(_valid_get_text_args(), pch_plain=c_void_p(), cch_plain_req=1),
        replace(_valid_get_text_args(), pcch_plain_ret=c_void_p()),
        replace(_valid_get_text_args(), prg_run_info=c_void_p(), c_run_info_req=1),
        replace(_valid_get_text_args(), pc_run_info_ret=c_void_p()),
        replace(_valid_get_text_args(), pacp_next=c_void_p()),
    ),
)
def test_get_text_rejects_invalid_buffer_contract(args: _GetTextArgs) -> None:
    assert _call_get_text(_new_text_store(), args) == hresult(E_INVALIDARG)


def test_apply_replace_dedup_is_limited_to_same_range_source_and_lock_generation() -> None:
    store = _new_text_store()
    store._lock_flags = TS_LF_READWRITE

    first = store._apply_replace_deduped(start=0, end=1, text="测", source="set_text")
    duplicate = store._apply_replace_deduped(start=0, end=1, text="测", source="set_text")
    different_range = store._apply_replace_deduped(start=1, end=2, text="测", source="set_text")

    assert first is not None
    assert duplicate is None
    assert different_range is not None
    assert different_range[0].text == "测测"


def test_apply_replace_dedup_does_not_cross_lock_generation() -> None:
    store = _new_text_store()
    store._lock_flags = TS_LF_READWRITE

    first = store._apply_replace_deduped(start=0, end=1, text="测", source="set_text")
    store._lock_generation += 1
    next_generation = store._apply_replace_deduped(start=0, end=1, text="测", source="set_text")

    assert first is not None
    assert next_generation is not None


def test_flush_buffered_selection_routes_to_document_selection() -> None:
    initial = IMETextDocumentSnapshot(
        text="abcd",
        selection_start=0,
        selection_end=0,
        composition_start=-1,
        composition_end=-1,
    )
    document = _RecordingDocument(initial)
    store = _new_text_store(snapshot=initial, document=document)
    store._lock_flags = TS_LF_READWRITE
    selection = TS_SELECTION_ACP(
        acpStart=2,
        acpEnd=3,
        style=TS_SELECTIONSTYLE(ase=TS_AE_END, fInterimChar=False),
    )

    result = store._set_selection(
        c_void_p(),
        1,
        ctypes.cast(ctypes.pointer(selection), c_void_p),
    )
    flushed = store.flush_buffered_document_update()

    assert result == hresult(S_OK)
    assert document.events == ["selection"]
    assert document.selection_call == (2, 3, False)
    assert flushed == document.snapshot
    assert store._buffered_update is None
    assert store._layout.snapshot == document.snapshot
    assert store._suppress_external_notifications is True


def test_flush_buffered_composition_routes_to_document_composition() -> None:
    initial = IMETextDocumentSnapshot(
        text="ab",
        selection_start=1,
        selection_end=1,
        composition_start=-1,
        composition_end=-1,
    )
    owner = _FakeOwner()
    owner.is_composing = True
    document = _RecordingDocument(initial)
    store = _new_text_store(snapshot=initial, document=document, owner=owner)
    store._lock_flags = TS_LF_READWRITE

    buffered = store._apply_replace_deduped(start=1, end=1, text="x", source="set_text")
    flushed = store.flush_buffered_document_update()

    assert buffered is not None
    assert document.events == ["composition"]
    assert document.composition_call == ("x", 1, 1, 2, 2, False)
    assert flushed == document.snapshot
    assert document.snapshot.text == "axb"
    assert store._buffered_update is None
    assert store._layout.snapshot == document.snapshot


def test_flush_buffered_commit_routes_minimal_text_change_to_document_replace() -> None:
    initial = IMETextDocumentSnapshot(
        text="abcd",
        selection_start=1,
        selection_end=3,
        composition_start=-1,
        composition_end=-1,
    )
    document = _RecordingDocument(initial)
    store = _new_text_store(snapshot=initial, document=document)
    store._lock_flags = TS_LF_READWRITE

    buffered = store._apply_replace_deduped(start=1, end=3, text="X", source="set_text")
    flushed = store.flush_buffered_document_update()

    assert buffered is not None
    assert document.events == ["replace"]
    assert document.replace_call == (1, 3, "X", 2, 2, False)
    assert flushed == document.snapshot
    assert document.snapshot.text == "aXd"
    assert store._buffered_update is None
    assert store._layout.snapshot == document.snapshot


def test_flush_buffered_update_without_document_clears_buffer() -> None:
    snapshot = IMETextDocumentSnapshot(
        text="abc",
        selection_start=1,
        selection_end=1,
        composition_start=-1,
        composition_end=-1,
    )
    layout = _LayoutState(snapshot=snapshot, document=None)
    store = TextStoreACPBridge(layout, cast(TSFLayoutBridge, _FakeOwner()))
    store._buffered_update = _BufferedDocumentUpdate(
        snapshot=snapshot,
        source="text",
        replace_start=0,
        replace_end=1,
        edit_start=0,
        edit_end=1,
        text="a",
        is_composition=False,
        base_text="abc",
    )

    flushed = store.flush_buffered_document_update()

    assert flushed is None
    assert store._buffered_update is None


def test_flush_notification_suppression_is_one_shot_for_matching_external_state() -> None:
    initial = IMETextDocumentSnapshot(
        text="ab",
        selection_start=1,
        selection_end=1,
        composition_start=-1,
        composition_end=-1,
    )
    document = _RecordingDocument(initial)
    store = _new_text_store(snapshot=initial, document=document)
    store._lock_flags = TS_LF_READWRITE
    store._sink = c_void_p(1)

    store._apply_replace_deduped(start=1, end=1, text="c", source="set_text")
    flushed = store.flush_buffered_document_update()
    suppressed = store.notify_external_state_change(
        previous_snapshot=flushed,
        previous_layout=(None, None),
    )

    assert flushed is not None
    assert suppressed is False
    assert store._suppress_external_notifications is False


@pytest.mark.parametrize("text", ["abc", "😀a𠀀b"])
@pytest.mark.parametrize("capacity", [1, 2, 8])
def test_get_text_reads_utf16_units_without_losing_partial_surrogates(text: str, capacity: int) -> None:
    snapshot = IMETextDocumentSnapshot(text, 0, 0, -1, -1)
    store = _new_text_store(snapshot=snapshot)
    expected = text.encode("utf-16-le")
    units: list[int] = []
    offset = 0
    while offset < len(expected) // 2:
        plain = ctypes.create_unicode_buffer(capacity + 1)
        plain[capacity] = "!"
        count, run_count, next_acp = wintypes.DWORD(), wintypes.DWORD(), wintypes.LONG()
        run = TS_RUNINFO()
        result = store._get_text(
            c_void_p(),
            offset,
            -1,
            ctypes.cast(plain, c_void_p),
            capacity,
            ctypes.cast(ctypes.pointer(count), c_void_p),
            ctypes.cast(ctypes.pointer(run), c_void_p),
            1,
            ctypes.cast(ctypes.pointer(run_count), c_void_p),
            ctypes.cast(ctypes.pointer(next_acp), c_void_p),
        )
        assert result == hresult(S_OK)
        expected_count = min(capacity, len(expected) // 2 - offset)
        assert count.value == run.uCount == expected_count
        assert run_count.value == 1
        assert next_acp.value == offset + expected_count
        assert plain[capacity] == "!"
        units.extend(ord(plain[index]) for index in range(count.value))
        offset = next_acp.value
    assert b"".join(unit.to_bytes(2, "little") for unit in units) == expected


def test_selection_end_and_query_insert_use_utf16_positions() -> None:
    snapshot = IMETextDocumentSnapshot("😀ab", 1, 2, -1, -1)
    document = _RecordingDocument(snapshot)
    store = _new_text_store(snapshot=snapshot, document=document)
    store._lock_flags = TS_LF_READWRITE
    selection = TS_SELECTION_ACP()
    fetched, end_acp = wintypes.DWORD(), wintypes.LONG()
    ptr = ctypes.cast(ctypes.pointer(selection), c_void_p)
    assert store._get_selection(c_void_p(), 0, 1, ptr, ctypes.cast(ctypes.pointer(fetched), c_void_p)) == S_OK
    assert (selection.acpStart, selection.acpEnd) == (2, 3)
    assert store._get_end_acp(c_void_p(), ctypes.cast(ctypes.pointer(end_acp), c_void_p)) == S_OK
    assert end_acp.value == 4
    start, end = wintypes.LONG(), wintypes.LONG()
    assert (
        store._query_insert(
            c_void_p(),
            3,
            4,
            2,
            ctypes.cast(ctypes.pointer(start), c_void_p),
            ctypes.cast(ctypes.pointer(end), c_void_p),
        )
        == S_OK
    )
    assert (start.value, end.value) == (3, 5)
    selection.acpStart, selection.acpEnd = 3, 4
    assert store._set_selection(c_void_p(), 1, ptr) == S_OK
    store.flush_buffered_document_update()
    assert document.selection_call == (2, 3, False)


@pytest.mark.parametrize("composing", [False, True])
def test_set_text_converts_native_replace_and_keeps_internal_character_ranges(composing: bool) -> None:
    snapshot = IMETextDocumentSnapshot("😀ab", 3, 3, 0 if composing else -1, 3 if composing else -1)
    document = _RecordingDocument(snapshot)
    owner = _FakeOwner()
    owner.is_composing = composing
    store = _new_text_store(snapshot=snapshot, document=document, owner=owner)
    store._lock_flags = TS_LF_READWRITE
    text, change = ctypes.create_unicode_buffer("X"), TS_TEXTCHANGE()
    assert (
        store._set_text(
            c_void_p(),
            0,
            2,
            3,
            ctypes.cast(text, c_void_p),
            1,
            ctypes.cast(ctypes.pointer(change), c_void_p),
        )
        == S_OK
    )
    assert store._snapshot().text == "😀Xb"
    assert (store._snapshot().selection_start, store._snapshot().selection_end) == (2, 2)
    assert (change.acpStart, change.acpOldEnd, change.acpNewEnd) == (2, 3, 3)
    store.flush_buffered_document_update()
    if composing:
        assert document.composition_call == ("😀Xb", 0, 3, 2, 2, False)
    else:
        assert document.replace_call == (1, 2, "X", 2, 2, False)


@pytest.mark.skipif(ctypes.sizeof(ctypes.c_wchar) != 2, reason="Requires native Windows WCHAR buffers")
@pytest.mark.parametrize("query_only", [False, True])
def test_insert_supplementary_text_uses_native_wchar_count(query_only: bool) -> None:
    snapshot = IMETextDocumentSnapshot("😀ab", 1, 2, -1, -1)
    document = _RecordingDocument(snapshot)
    store = _new_text_store(snapshot=snapshot, document=document)
    store._lock_flags = TS_LF_READWRITE
    text = ctypes.create_unicode_buffer("𠀀")
    start, end, change = wintypes.LONG(), wintypes.LONG(), TS_TEXTCHANGE()
    assert (
        store._insert_text_at_selection(
            c_void_p(),
            TS_IAS_QUERYONLY if query_only else 0,
            c_void_p() if query_only else ctypes.cast(text, c_void_p),
            2,
            ctypes.cast(ctypes.pointer(start), c_void_p),
            ctypes.cast(ctypes.pointer(end), c_void_p),
            ctypes.cast(ctypes.pointer(change), c_void_p),
        )
        == S_OK
    )
    assert (start.value, end.value) == (2, 4)
    assert (change.acpStart, change.acpOldEnd, change.acpNewEnd) == (2, 3, 4)
    if query_only:
        assert store._snapshot() == snapshot
        assert document.events == []
    else:
        store.flush_buffered_document_update()
        assert document.replace_call == (1, 2, "𠀀", 2, 2, False)
        assert document.snapshot.text == "😀𠀀b"


def test_native_composition_ranges_reach_commit_as_character_indices(monkeypatch: pytest.MonkeyPatch) -> None:
    snapshot = IMETextDocumentSnapshot("😀𠀀a", 2, 2, 1, 2)
    document = _RecordingDocument(snapshot)
    bridge = TSFLayoutBridge()
    bridge._layout.snapshot = snapshot
    bridge._layout.document = document

    def native_range(_: c_void_p | None) -> tuple[int, int]:
        return 2, 4

    monkeypatch.setattr(tsf_bridge_composition, "_range_pointer_to_acp_range", native_range)
    bridge.handle_start_composition(composition_view=c_void_p())
    assert bridge.composition_range == (1, 2)
    bridge.handle_update_composition(composition_view=c_void_p(), range_new=c_void_p())
    assert bridge.composition_range == (1, 2)
    bridge.handle_end_composition()
    assert document.replace_call == (1, 2, "𠀀", 2, 2, False)
    assert bridge.composition_range is None


def test_external_text_notification_uses_utf16_change(monkeypatch: pytest.MonkeyPatch) -> None:
    before = IMETextDocumentSnapshot("😀ab", 1, 1, -1, -1)
    after = IMETextDocumentSnapshot("😀𠀀b", 2, 2, -1, -1)
    store = _new_text_store(snapshot=after)
    store._sink = c_void_p(1)
    store._sink_mask = TS_AS_TEXT_CHANGE
    changes: list[tuple[int, int, int]] = []

    def notify(_: c_void_p, change: TS_TEXTCHANGE) -> None:
        changes.append((change.acpStart, change.acpOldEnd, change.acpNewEnd))

    monkeypatch.setattr(tsf_text_store, "_sink_on_text_change", notify)
    assert store.notify_external_state_change(previous_snapshot=before, previous_layout=(None, None))
    assert changes == [(2, 3, 4)]


def test_transient_ascii_end_defers_without_commit_key_and_finalizes_on_demand() -> None:
    snapshot = IMETextDocumentSnapshot("测abc", 4, 4, 1, 4)
    document = _RecordingDocument(snapshot)
    bridge = TSFLayoutBridge()
    bridge._layout.snapshot = snapshot
    bridge._layout.document = document
    bridge.handle_start_composition(composition_view=c_void_p())
    bridge.observe_key_trace(virtual_key=0x41, pressed=True, flags=0)

    bridge.handle_end_composition()

    assert bridge.is_transient_ascii_deferred is True
    assert bridge.is_composing is True
    assert bridge.has_transient_ascii_preedit is True
    assert document.replace_call is None

    assert bridge.finalize_transient_ascii_preedit() is True
    assert document.replace_call == (1, 4, "abc", 4, 4, False)
    assert bridge.is_transient_ascii_deferred is False
    assert bridge.is_composing is False
    assert bridge.has_transient_ascii_preedit is False
    assert bridge.finalize_transient_ascii_preedit() is False


def test_transient_ascii_end_finalizes_immediately_after_bare_shift_tap() -> None:
    snapshot = IMETextDocumentSnapshot("测abc", 4, 4, 1, 4)
    document = _RecordingDocument(snapshot)
    bridge = TSFLayoutBridge()
    bridge._layout.snapshot = snapshot
    bridge._layout.document = document
    bridge.handle_start_composition(composition_view=c_void_p())
    bridge.observe_key_trace(virtual_key=0x10, pressed=True, flags=0)
    bridge.observe_key_trace(virtual_key=0x10, pressed=False, flags=0)

    bridge.handle_end_composition()

    assert document.replace_call == (1, 4, "abc", 4, 4, False)
    assert bridge.is_transient_ascii_deferred is False
    assert bridge.is_composing is False
    assert bridge.has_transient_ascii_preedit is False


def test_shift_letter_chord_does_not_force_transient_ascii_finalize() -> None:
    snapshot = IMETextDocumentSnapshot("abcA", 4, 4, 0, 4)
    document = _RecordingDocument(snapshot)
    bridge = TSFLayoutBridge()
    bridge._layout.snapshot = snapshot
    bridge._layout.document = document
    bridge.handle_start_composition(composition_view=c_void_p())
    bridge.observe_key_trace(virtual_key=0x10, pressed=True, flags=0)
    bridge.observe_key_trace(virtual_key=0x41, pressed=True, flags=0)
    bridge.observe_key_trace(virtual_key=0x10, pressed=True, flags=1 << 30)
    bridge.observe_key_trace(virtual_key=0x41, pressed=False, flags=0)
    bridge.observe_key_trace(virtual_key=0x10, pressed=False, flags=0)

    bridge.handle_end_composition()

    assert bridge.is_transient_ascii_deferred is True
    assert bridge.is_composing is True
    assert document.replace_call is None


@pytest.mark.parametrize("virtual_key", [0x0D, 0x14, 0x1B, 0x20, 0x31])
def test_transient_ascii_end_finalizes_immediately_after_commit_keys(virtual_key: int) -> None:
    snapshot = IMETextDocumentSnapshot("abc", 3, 3, 0, 3)
    document = _RecordingDocument(snapshot)
    bridge = TSFLayoutBridge()
    bridge._layout.snapshot = snapshot
    bridge._layout.document = document
    bridge.handle_start_composition(composition_view=c_void_p())
    bridge.observe_key_trace(virtual_key=virtual_key, pressed=True, flags=0)

    bridge.handle_end_composition()

    assert document.replace_call == (0, 3, "abc", 3, 3, False)
    assert bridge.is_transient_ascii_deferred is False
    assert bridge.is_composing is False


def test_finalize_transient_ascii_preedit_while_locked_waits_for_lock_release() -> None:
    snapshot = IMETextDocumentSnapshot("abc", 3, 3, 0, 3)
    document = _RecordingDocument(snapshot)
    bridge = TSFLayoutBridge()
    bridge._layout.snapshot = snapshot
    bridge._layout.document = document
    bridge.handle_start_composition(composition_view=c_void_p())
    bridge.handle_end_composition()
    assert bridge.is_transient_ascii_deferred is True

    bridge._text_store._lock_flags = TS_LF_READWRITE
    assert bridge.finalize_transient_ascii_preedit() is False
    assert document.replace_call is None

    bridge._text_store._lock_flags = 0
    bridge.on_text_store_lock_released()
    assert document.replace_call == (0, 3, "abc", 3, 3, False)
    assert bridge.is_transient_ascii_deferred is False
    assert bridge.is_composing is False
