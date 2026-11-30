from __future__ import annotations

import ctypes

from nexus_web.runtime.input.ime.platform.windows.tsf_text_store_state import (
    _project_get_text_span,
    _TextStoreStateBase,
    _write_wstring,
)
from nexus_web.runtime.input.ime.platform.windows.tsf_types import TS_LF_READ, TS_LF_READWRITE


def test_write_wstring_uses_full_tsf_buffer_capacity() -> None:
    buffer = ctypes.create_unicode_buffer(2)
    written = _write_wstring(ctypes.cast(buffer, ctypes.c_void_p), "你好", capacity=2)

    assert written == 2
    assert buffer[0] == "你"
    assert buffer[1] == "好"


def test_project_get_text_span_uses_full_plain_capacity() -> None:
    assert _project_get_text_span(
        start=3,
        end=7,
        has_plain_buffer=True,
        plain_capacity=4,
        has_run_info_buffer=False,
    ) == (3, 7)


def test_read_lock_is_not_treated_as_readwrite_lock() -> None:
    state = object.__new__(_TextStoreStateBase)
    state._lock_flags = TS_LF_READ

    assert state._has_read_lock() is True
    assert state._has_readwrite_lock() is False

    state._lock_flags = TS_LF_READWRITE

    assert state._has_readwrite_lock() is True
