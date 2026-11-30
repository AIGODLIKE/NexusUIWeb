from __future__ import annotations

import re
from contextlib import closing

import pytest

from nexus_web.runtime.helper import upstream
from nexus_web.runtime.helper.upstream import (
    _HEADER_COALESCED_LOSSY_OFFSET,
    _HEADER_CORRUPTED_OFFSET,
    _HEADER_HEAD_SEQUENCE_OFFSET,
    _HEADER_TAIL_SEQUENCE_OFFSET,
    _SLOT_CHANNEL_OFFSET,
    _SLOT_KIND_LEN_OFFSET,
    _SLOT_KIND_OFFSET,
    _SLOT_PAYLOAD_LEN_OFFSET,
    _SLOT_PAYLOAD_OFFSET,
    _SLOT_SEQUENCE_OFFSET,
    _SLOT_STATE_OFFSET,
    _SLOT_SURFACE_LEN_OFFSET,
    _SLOT_SURFACE_OFFSET,
    UPSTREAM_CHANNEL_BRIDGE,
    UPSTREAM_CHANNEL_WEBUI,
    UPSTREAM_HEADER_SIZE,
    UPSTREAM_SLOT_HEADER_SIZE,
    UPSTREAM_STATE_CONSUMED,
    UPSTREAM_STATE_READY,
    UPSTREAM_STATE_WRITING,
    HostUpstreamChannel,
    create_host_upstream_channel,
)
from nexus_web.runtime.helper.upstream_pending import UpstreamChannelError
from qa.tests._paths import REPO_ROOT
from qa.tests.runtime.helper._upstream_test_writer import write_page_fault, write_upstream_event

_REPO_ROOT = REPO_ROOT


def _channel(*, slot_count: int = 4, payload_capacity: int = 128) -> HostUpstreamChannel:
    return create_host_upstream_channel(slot_count=slot_count, payload_capacity=payload_capacity)


def test_failed_native_reader_load_releases_shared_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    memory_type = upstream._WindowsUpstreamMemory if upstream.os.name == "nt" else upstream._PosixUpstreamMemory
    allocated: list[upstream._UpstreamMemory] = []

    def allocate(*, size: int) -> upstream._UpstreamMemory:
        memory = memory_type(size=size)
        allocated.append(memory)
        return memory

    def unavailable(*, payload_capacity: int) -> upstream.NativeUpstreamReader:
        raise OSError("native page fault reader symbol is missing")

    monkeypatch.setattr(upstream, memory_type.__name__, allocate)
    monkeypatch.setattr(upstream.NativeUpstreamReader, "load", unavailable)
    try:
        with pytest.raises(OSError, match="native page fault reader symbol is missing"):
            _channel()
        assert len(allocated) == 1
        assert allocated[0].transfer_fd is None
        assert allocated[0].transfer_handle is None
        with pytest.raises((OSError, ValueError), match="closed"):
            allocated[0].base_address()
    finally:
        for memory in allocated:
            memory.close()


def _write_webui(channel: HostUpstreamChannel, surface_id: str, payload: str) -> bool:
    written: bool = write_upstream_event(
        channel,
        logical_channel=UPSTREAM_CHANNEL_WEBUI,
        surface_id=surface_id,
        kind="ordered",
        payload=payload.encode("utf-8"),
    )
    return written


# INTENTIONAL_KEEP: Source reads stay local to this standalone contract test.
def _source(path: str) -> str:
    return (_REPO_ROOT / path).read_text(encoding="utf-8")


def _const_value(source: str, name: str) -> int:
    match = re.search(rf"\b{name}\s*=\s*(0x[0-9A-Fa-f]+|\d+)", source)
    assert match is not None, name
    return int(match.group(1), 0)


def _cpp_writer_layout(source: str) -> dict[str, int]:
    return {
        "header_head": _const_value(source, "kHeaderHeadSequenceOffset"),
        "header_tail": _const_value(source, "kHeaderTailSequenceOffset"),
        "header_coalesced_lossy": _const_value(source, "kHeaderCoalescedLossyOffset"),
        "header_corrupted": _const_value(source, "kHeaderCorruptedOffset"),
        "slot_state": _const_value(source, "kSlotStateOffset"),
        "slot_channel": _const_value(source, "kSlotChannelOffset"),
        "slot_kind_len": _const_value(source, "kSlotKindLenOffset"),
        "slot_surface_len": _const_value(source, "kSlotSurfaceLenOffset"),
        "slot_sequence": _const_value(source, "kSlotSequenceOffset"),
        "slot_payload_len": _const_value(source, "kSlotPayloadLenOffset"),
        "slot_surface": _const_value(source, "kSlotSurfaceOffset"),
        "slot_kind": _const_value(source, "kSlotKindOffset"),
        "slot_payload": _const_value(source, "kSlotPayloadOffset"),
        "state_ready": _const_value(source, "kStateReady"),
        "state_consumed": _const_value(source, "kStateConsumed"),
        "channel_webui": _const_value(source, "kChannelWebUI"),
        "channel_bridge": _const_value(source, "kChannelBridge"),
    }


def _native_macos_reader_layout(source: str) -> dict[str, int]:
    return {
        "slot_state": _const_value(source, "kUpstreamStateOffset"),
        "slot_channel": _const_value(source, "kUpstreamChannelOffset"),
        "slot_kind_len": _const_value(source, "kUpstreamKindLenOffset"),
        "slot_surface_len": _const_value(source, "kUpstreamSurfaceLenOffset"),
        "slot_sequence": _const_value(source, "kUpstreamSequenceOffset"),
        "slot_payload_len": _const_value(source, "kUpstreamPayloadLenOffset"),
        "slot_surface": _const_value(source, "kUpstreamSurfaceOffset"),
        "slot_kind": _const_value(source, "kUpstreamKindOffset"),
        "slot_payload": _const_value(source, "kUpstreamPayloadOffset"),
        "state_ready": _const_value(source, "kUpstreamStateReady"),
        "state_consumed": _const_value(source, "kUpstreamStateConsumed"),
        "channel_webui": _const_value(source, "kUpstreamChannelWebUI"),
        "channel_bridge": _const_value(source, "kUpstreamChannelBridge"),
    }


def _native_windows_reader_layout(source: str) -> dict[str, int]:
    return {
        "slot_state": _const_value(source, "NEXUS_UPSTREAM_STATE_OFFSET"),
        "slot_channel": _const_value(source, "NEXUS_UPSTREAM_CHANNEL_OFFSET"),
        "slot_kind_len": _const_value(source, "NEXUS_UPSTREAM_KIND_LEN_OFFSET"),
        "slot_surface_len": _const_value(source, "NEXUS_UPSTREAM_SURFACE_LEN_OFFSET"),
        "slot_sequence": _const_value(source, "NEXUS_UPSTREAM_SEQUENCE_OFFSET"),
        "slot_payload_len": _const_value(source, "NEXUS_UPSTREAM_PAYLOAD_LEN_OFFSET"),
        "slot_surface": _const_value(source, "NEXUS_UPSTREAM_SURFACE_OFFSET"),
        "slot_kind": _const_value(source, "NEXUS_UPSTREAM_KIND_OFFSET"),
        "slot_payload": _const_value(source, "NEXUS_UPSTREAM_PAYLOAD_OFFSET"),
        "state_ready": _const_value(source, "NEXUS_UPSTREAM_STATE_READY"),
        "state_consumed": _const_value(source, "NEXUS_UPSTREAM_STATE_CONSUMED"),
        "channel_webui": _const_value(source, "NEXUS_UPSTREAM_CHANNEL_WEBUI"),
        "channel_bridge": _const_value(source, "NEXUS_UPSTREAM_CHANNEL_BRIDGE"),
    }


def test_upstream_slot_layout_constants_match_all_readers_and_writers() -> None:
    expected = {
        "header_head": _HEADER_HEAD_SEQUENCE_OFFSET,
        "header_tail": _HEADER_TAIL_SEQUENCE_OFFSET,
        "header_coalesced_lossy": _HEADER_COALESCED_LOSSY_OFFSET,
        "header_corrupted": _HEADER_CORRUPTED_OFFSET,
        "slot_state": _SLOT_STATE_OFFSET,
        "slot_channel": _SLOT_CHANNEL_OFFSET,
        "slot_kind_len": _SLOT_KIND_LEN_OFFSET,
        "slot_surface_len": _SLOT_SURFACE_LEN_OFFSET,
        "slot_sequence": _SLOT_SEQUENCE_OFFSET,
        "slot_payload_len": _SLOT_PAYLOAD_LEN_OFFSET,
        "slot_surface": _SLOT_SURFACE_OFFSET,
        "slot_kind": _SLOT_KIND_OFFSET,
        "slot_payload": _SLOT_PAYLOAD_OFFSET,
        "state_ready": UPSTREAM_STATE_READY,
        "state_consumed": UPSTREAM_STATE_CONSUMED,
        "channel_webui": UPSTREAM_CHANNEL_WEBUI,
        "channel_bridge": UPSTREAM_CHANNEL_BRIDGE,
    }
    reader_expected = {key: value for key, value in expected.items() if not key.startswith("header_")}

    assert _cpp_writer_layout(_source("nexus_web/cef/helper_src/common/contract/upstream_event_ring.cc")) == expected
    assert (
        _native_macos_reader_layout(_source("nexus_web/native/src/macos/nexus_web_bridge_macos.mm")) == reader_expected
    )
    assert (
        _native_windows_reader_layout(_source("nexus_web/native/src/windows/nexus_web_bridge_windows_upstream.c"))
        == reader_expected
    )


def test_upstream_channel_drains_fifo_and_wraps_slots() -> None:
    with closing(_channel(slot_count=2)) as channel:
        assert _write_webui(channel, "surface.one", "one")
        assert _write_webui(channel, "surface.one", "two")

        assert [event.payload.decode("utf-8") for event in channel.drain()] == ["one", "two"]

        assert _write_webui(channel, "surface.one", "three")
        assert _write_webui(channel, "surface.one", "four")

        assert [event.payload.decode("utf-8") for event in channel.drain()] == ["three", "four"]


def test_upstream_channel_refuses_to_overwrite_ready_slot() -> None:
    with closing(_channel(slot_count=2)) as channel:
        assert _write_webui(channel, "surface.one", "one")
        assert _write_webui(channel, "surface.one", "two")
        assert not _write_webui(channel, "surface.one", "three")


def test_upstream_channel_rejects_bad_header() -> None:
    with closing(_channel()) as channel:
        assert _write_webui(channel, "surface.one", "one")
        channel._memory.write(0, b"BAD!")
        with pytest.raises(UpstreamChannelError, match="header"):
            channel.drain()


def test_upstream_channel_ignores_half_written_slot() -> None:
    with closing(_channel(slot_count=2)) as channel:
        slot_stride = UPSTREAM_SLOT_HEADER_SIZE + channel.payload_capacity
        slot_offset = UPSTREAM_HEADER_SIZE + slot_stride
        channel._memory.write_u8(slot_offset, UPSTREAM_STATE_WRITING)

        assert channel.drain() == ()


def test_upstream_channel_rejects_corrupt_ready_slot() -> None:
    with closing(_channel(slot_count=2)) as channel:
        slot_stride = UPSTREAM_SLOT_HEADER_SIZE + channel.payload_capacity
        slot_offset = UPSTREAM_HEADER_SIZE + slot_stride
        channel._memory.write_u8(slot_offset, UPSTREAM_STATE_READY)

        assert channel.drain() == ()


def test_upstream_channel_consumes_corrupt_matching_slot() -> None:
    with closing(_channel(slot_count=2)) as channel:
        slot_stride = UPSTREAM_SLOT_HEADER_SIZE + channel.payload_capacity
        slot_offset = UPSTREAM_HEADER_SIZE + slot_stride
        channel._memory.write(_HEADER_HEAD_SEQUENCE_OFFSET, (1).to_bytes(8, "little"))
        channel._memory.write(slot_offset + 8, (1).to_bytes(8, "little"))
        channel._memory.write_u8(slot_offset, UPSTREAM_STATE_READY)
        with pytest.raises(UpstreamChannelError, match="corrupt"):
            channel.drain()
        assert channel._memory.read_u8(slot_offset) == UPSTREAM_STATE_CONSUMED
        assert _write_webui(channel, "surface.one", "after-corrupt")
        [event] = channel.drain()
        assert event.payload == b"after-corrupt"


def test_upstream_channel_preserves_bridge_payload_source() -> None:
    with closing(_channel()) as channel:
        assert write_upstream_event(
            channel,
            logical_channel=UPSTREAM_CHANNEL_BRIDGE,
            surface_id="surface.main",
            kind="ime_viewport_rect",
            payload=b"ime_probe_rect,1,2,3,4",
        )

        [event] = channel.drain()
        assert event.logical_channel == UPSTREAM_CHANNEL_BRIDGE
        assert event.payload == b"ime_probe_rect,1,2,3,4"


def test_page_faults_survive_full_queue_repeated_reads_and_surface_cleanup() -> None:
    from nexus_web.runtime.helper.event_readback import HelperEventReadback
    from nexus_web.runtime.helper.page_faults import PAGE_FAULT_AREA_SIZE, PageFault

    with closing(_channel(slot_count=1, payload_capacity=63)) as channel:
        assert (channel.size - PAGE_FAULT_AREA_SIZE) % 8 == 0
        assert _write_webui(channel, "surface", "full")
        assert not _write_webui(channel, "surface", "blocked")
        write_page_fault(channel, reason="初始化失败")
        expected = (PageFault(channel.epoch, 1, "surface", "document", "初始化失败", 1, 1),)
        assert channel.read_page_faults() == expected
        HelperEventReadback().forget_surface("surface")
        assert channel.read_page_faults() == expected
        channel.drain()
        assert channel.read_page_faults() == expected
        channel.close()
        assert channel.read_page_faults() == ()


@pytest.mark.parametrize("state", [0, 1, 3, 4])
def test_page_fault_reader_never_copies_unpublished_or_pinned_slots(state: int) -> None:
    from nexus_web.runtime.helper.page_faults import PAGE_FAULT_AREA_SIZE

    with closing(_channel()) as channel:
        write_page_fault(channel)
        offset = channel.size - PAGE_FAULT_AREA_SIZE
        channel._memory.write_u8(offset, state)
        assert channel.read_page_faults() == ()
        assert channel._memory.read_u8(offset) == state


def test_page_fault_reader_rejects_corrupt_bounds_without_consuming() -> None:
    from nexus_web.runtime.helper.page_faults import PAGE_FAULT_AREA_SIZE

    with closing(_channel()) as channel:
        write_page_fault(channel)
        offset = channel.size - PAGE_FAULT_AREA_SIZE
        channel._memory.write(offset + 32, (257).to_bytes(4, "little"))
        with pytest.raises(ValueError, match="bounds"):
            channel.read_page_faults()
        assert channel._memory.read_u8(offset) == 2


@pytest.mark.parametrize("indices", [(), (31,), (0, 9, 30, 63), tuple(range(64))])
def test_batch_read_calls_native_once_and_returns_independent_records(indices: tuple[int, ...]) -> None:
    from unittest.mock import Mock

    from nexus_web.runtime.helper.page_faults import PAGE_FAULT_AREA_SIZE, PAGE_FAULT_SIZE

    with closing(_channel()) as channel:
        reader = channel._native_reader
        counted = Mock(wraps=reader._copy_fault)
        reader._copy_fault = counted
        for index in indices:
            write_page_fault(channel, index=index)
        first = channel.read_page_faults()
        assert counted.call_count == 1
        assert [fault.sequence for fault in first] == [index + 1 for index in indices]
        for index in indices:
            channel._memory.write_u8(channel.size - PAGE_FAULT_AREA_SIZE + index * PAGE_FAULT_SIZE, 0)
        assert channel.read_page_faults() == ()
        assert counted.call_count == 2
        assert [fault.sequence for fault in first] == [index + 1 for index in indices]


def test_old_library_without_batch_entry_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    import ctypes
    from pathlib import Path

    from nexus_web.runtime.helper import upstream_native

    with closing(_channel()) as channel:
        library = channel._native_reader._library
        monkeypatch.setattr(library, "nexus_web_bridge_upstream_copy_faults", None)

        def legacy_library(_path: Path, *, required: bool, tag: str) -> ctypes.CDLL:
            return library

        monkeypatch.setattr(upstream_native, "load_cdll_path", legacy_library)
        with pytest.raises(OSError, match="page fault reader symbol is missing"):
            upstream_native.NativeUpstreamReader.load(payload_capacity=128)


@pytest.mark.parametrize("operation", ["read_page_faults", "drain", "close"])
def test_upstream_mapping_operations_reject_other_threads(operation: str) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from nexus_web.contracts.thread_affinity import WebThreadAffinityError

    with closing(_channel()) as channel, ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(WebThreadAffinityError):
            executor.submit(getattr(channel, operation)).result()
        write_page_fault(channel)
        assert len(channel.read_page_faults()) == 1
