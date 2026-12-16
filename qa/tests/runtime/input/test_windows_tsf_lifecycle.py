from __future__ import annotations

import ctypes
import threading
from ctypes import c_void_p
from typing import cast

import pytest

from nexus_web.runtime.input.ime.platform.protocols import IMETextDocumentSnapshot
from nexus_web.runtime.input.ime.platform.windows import tsf_bridge
from nexus_web.runtime.input.ime.platform.windows.tsf_bridge import TSFLayoutBridge
from nexus_web.runtime.input.ime.platform.windows.tsf_com import SpaceKeyTrace
from nexus_web.runtime.input.ime.platform.windows.tsf_types import S_OK


class _FakeOle32:
    def __init__(self) -> None:
        self.uninitialize_calls = 0

    def CoUninitialize(self) -> None:
        self.uninitialize_calls += 1


@pytest.mark.parametrize("raises", [False, True])
def test_key_trace_unsubscribe_failure_retains_owner_thread_teardown(
    monkeypatch: pytest.MonkeyPatch, raises: bool
) -> None:
    attempts: list[int] = []
    released: list[object] = []

    def close(trace: SpaceKeyTrace) -> int:
        attempts.append(id(trace))
        if raises and len(attempts) == 1:
            raise RuntimeError("key trace unsubscription failure")
        return -1 if len(attempts) == 1 else 0

    monkeypatch.setattr(SpaceKeyTrace, "close", close)
    monkeypatch.setattr(tsf_bridge, "IS_WINDOWS", True)
    monkeypatch.setattr(tsf_bridge, "_release", released.append)
    bridge = TSFLayoutBridge()
    bridge._thread_id = threading.get_ident()
    trace = SpaceKeyTrace(lambda pressed, flags: None)
    bridge._key_trace = trace
    bridge._coinit_result = -1
    with pytest.raises(RuntimeError, match="key trace unsubscription"):
        bridge.shutdown()
    assert bridge._pending_teardown is not None
    assert bridge._pending_teardown.key_trace is trace
    assert released == []
    bridge.shutdown()
    assert attempts == [id(trace), id(trace)]
    assert bridge._pending_teardown is None


def test_key_trace_only_observes_space_and_stops_before_unsubscribe() -> None:
    events: list[tuple[bool, int]] = []
    trace = SpaceKeyTrace(lambda pressed, flags: events.append((pressed, flags)))
    trace._down(c_void_p(), 0x20, 1)
    trace._down(c_void_p(), 0x20, (1 << 30) | 1)
    trace._up(c_void_p(), 0x20, (1 << 31) | 1)
    trace._down(c_void_p(), 0x41, 1)
    assert events == [(True, 1), (True, (1 << 30) | 1), (False, (1 << 31) | 1)]
    assert trace.close() == 0
    trace._down(c_void_p(), 0x20, 1)
    assert len(events) == 3


def test_key_trace_optional_on_key_observes_all_keys_and_stops_on_close() -> None:
    space_events: list[tuple[bool, int]] = []
    all_events: list[tuple[int, bool, int]] = []
    trace = SpaceKeyTrace(
        lambda pressed, flags: space_events.append((pressed, flags)),
        on_key=lambda key, pressed, flags: all_events.append((key, pressed, flags)),
    )
    trace._down(c_void_p(), 0x10, 0)
    trace._up(c_void_p(), 0x10, 0)
    trace._down(c_void_p(), 0x0D, 1 << 24)
    trace._down(c_void_p(), 0x20, 1)
    assert space_events == [(True, 1)]
    assert all_events == [(0x10, True, 0), (0x10, False, 0), (0x0D, True, 1 << 24), (0x20, True, 1)]
    assert trace.close() == 0
    trace._down(c_void_p(), 0x10, 0)
    assert len(all_events) == 4


def _dirty_bridge() -> TSFLayoutBridge:
    bridge = TSFLayoutBridge()
    bridge._layout.hwnd = 500
    bridge._layout.view_screen_rect = (10, 20, 300, 400)
    bridge._layout.text_screen_rect = (40, 50, 41, 70)
    bridge._layout.document = None
    bridge._layout.snapshot = IMETextDocumentSnapshot(
        text="abc",
        selection_start=1,
        selection_end=1,
        composition_start=0,
        composition_end=3,
    )
    bridge._layout_cache.update(
        hwnd=500,
        view_screen_rect=(10, 20, 300, 400),
        text_screen_rect=(40, 50, 41, 70),
    )
    bridge._composition.activate()
    bridge._composition.set_range(0, 3)
    bridge._transient_ascii_preedit_active = True
    return bridge


def test_tsf_shutdown_on_owner_thread_releases_runtime_and_clears_logical_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int | None]] = []

    def pop(document_mgr: c_void_p) -> int:
        calls.append(("pop", document_mgr.value))
        return 0

    def associate_focus(
        thread_mgr: c_void_p,
        hwnd: int,
        document_mgr: c_void_p | None,
    ) -> tuple[int, c_void_p | None]:
        calls.append(("associate", thread_mgr.value))
        calls.append(("associate_hwnd", hwnd))
        calls.append(("associate_doc", None if document_mgr is None else document_mgr.value))
        return 0, c_void_p(41)

    def deactivate(thread_mgr: c_void_p) -> int:
        calls.append(("deactivate", thread_mgr.value))
        return 0

    def release(pointer: c_void_p | int | None) -> None:
        value = getattr(pointer, "value", pointer)
        if isinstance(value, int):
            calls.append(("release", value))

    monkeypatch.setattr(tsf_bridge, "IS_WINDOWS", True)
    monkeypatch.setattr(tsf_bridge, "_document_mgr_pop", pop)
    monkeypatch.setattr(tsf_bridge, "_thread_mgr_associate_focus", associate_focus)
    monkeypatch.setattr(tsf_bridge, "_thread_mgr_deactivate", deactivate)
    monkeypatch.setattr(tsf_bridge, "_release", release)

    bridge = _dirty_bridge()
    fake_ole32 = _FakeOle32()
    bridge._ole32 = cast(ctypes.CDLL, fake_ole32)
    bridge._thread_id = threading.get_ident()
    bridge._thread_mgr = c_void_p(10)
    bridge._document_mgr = c_void_p(20)
    bridge._context = c_void_p(30)
    bridge._focused_hwnd = 500
    bridge._previous_document_mgr = c_void_p(40)
    bridge._coinit_result = S_OK

    bridge.shutdown()

    assert calls == [
        ("pop", 20),
        ("associate", 10),
        ("associate_hwnd", 500),
        ("associate_doc", 40),
        ("release", 41),
        ("release", 40),
        ("deactivate", 10),
        ("release", 30),
        ("release", 20),
        ("release", 10),
    ]
    assert fake_ole32.uninitialize_calls == 1
    assert bridge._thread_mgr is None
    assert bridge._document_mgr is None
    assert bridge._context is None
    assert bridge._focused_hwnd is None
    assert bridge._previous_document_mgr is None
    assert bridge._coinit_result is None
    assert bridge._thread_id is None
    assert bridge._layout.hwnd is None
    assert bridge._layout.snapshot is None
    assert bridge._layout_cache.key is None
    assert bridge.composition_range is None
    assert bridge.has_transient_ascii_preedit is False


def test_tsf_shutdown_from_non_owner_thread_defers_teardown_and_clears_logical_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tsf_bridge, "IS_WINDOWS", True)
    monkeypatch.setattr(tsf_bridge.threading, "get_ident", lambda: 222)
    drained: list[object] = []

    def teardown(self: TSFLayoutBridge, pending: object) -> None:
        del self
        drained.append(pending)

    monkeypatch.setattr(TSFLayoutBridge, "_teardown_runtime_handles", teardown)

    bridge = _dirty_bridge()
    bridge._thread_id = 111
    bridge._thread_mgr = c_void_p(10)
    bridge._document_mgr = c_void_p(20)
    bridge._context = c_void_p(30)
    bridge._focused_hwnd = 500
    bridge._previous_document_mgr = c_void_p(40)
    bridge._coinit_result = S_OK

    bridge.shutdown()

    pending = bridge._pending_teardown
    assert pending is not None
    assert pending.owner_thread_id == 111
    assert bridge._thread_mgr is None
    assert bridge._document_mgr is None
    assert bridge._context is None
    assert bridge._focused_hwnd is None
    assert bridge._previous_document_mgr is None
    assert bridge._coinit_result is None
    assert bridge._thread_id == 111
    assert bridge._layout.hwnd is None
    assert bridge._layout.snapshot is None
    assert bridge._layout_cache.key is None
    assert bridge.composition_range is None
    assert bridge.has_transient_ascii_preedit is False
    assert drained == []

    bridge._drain_pending_teardown(111)

    assert drained == [pending]
    assert bridge._pending_teardown is None
