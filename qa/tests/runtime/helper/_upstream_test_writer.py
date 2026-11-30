"""QA writer for the helper-to-host upstream shared-memory protocol."""

from __future__ import annotations

import struct

from nexus_web.runtime.helper.upstream import (
    _HEADER_HEAD_SEQUENCE_OFFSET,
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
    UPSTREAM_MAX_KIND_BYTES,
    UPSTREAM_MAX_SURFACE_ID_BYTES,
    UPSTREAM_SLOT_HEADER_SIZE,
    UPSTREAM_STATE_CONSUMED,
    UPSTREAM_STATE_EMPTY,
    UPSTREAM_STATE_READY,
    UPSTREAM_STATE_WRITING,
    HostUpstreamChannel,
)


def write_upstream_event(
    channel: HostUpstreamChannel,
    *,
    logical_channel: int,
    surface_id: str,
    kind: str,
    payload: bytes,
) -> bool:
    """Write one event as a native Helper writer would."""

    if channel._closed:
        return False
    surface_bytes = surface_id.encode("utf-8")
    kind_bytes = kind.encode("utf-8")
    if (
        not surface_bytes
        or len(surface_bytes) > UPSTREAM_MAX_SURFACE_ID_BYTES
        or not kind_bytes
        or len(kind_bytes) > UPSTREAM_MAX_KIND_BYTES
        or not payload
        or len(payload) > channel._payload_capacity
        or logical_channel not in {UPSTREAM_CHANNEL_WEBUI, UPSTREAM_CHANNEL_BRIDGE}
    ):
        return False
    sequence = channel._read_u64(_HEADER_HEAD_SEQUENCE_OFFSET) + 1
    slot_offset = channel._slot_offset(sequence)
    state = channel._memory.read_u8(slot_offset + _SLOT_STATE_OFFSET)
    if state not in {UPSTREAM_STATE_EMPTY, UPSTREAM_STATE_CONSUMED}:
        return False
    channel._memory.write_u8(slot_offset + _SLOT_STATE_OFFSET, UPSTREAM_STATE_WRITING)
    channel._memory.write(slot_offset + _SLOT_CHANNEL_OFFSET, b"\x00" * (UPSTREAM_SLOT_HEADER_SIZE - 1))
    channel._memory.write_u8(slot_offset + _SLOT_CHANNEL_OFFSET, logical_channel)
    channel._memory.write_u8(slot_offset + _SLOT_KIND_LEN_OFFSET, len(kind_bytes))
    channel._memory.write_u8(slot_offset + _SLOT_SURFACE_LEN_OFFSET, len(surface_bytes))
    channel._memory.write(slot_offset + _SLOT_SEQUENCE_OFFSET, sequence.to_bytes(8, "little"))
    channel._memory.write(slot_offset + _SLOT_PAYLOAD_LEN_OFFSET, len(payload).to_bytes(4, "little"))
    channel._memory.write(slot_offset + _SLOT_SURFACE_OFFSET, surface_bytes)
    channel._memory.write(slot_offset + _SLOT_KIND_OFFSET, kind_bytes)
    channel._memory.write(slot_offset + _SLOT_PAYLOAD_OFFSET, payload)
    channel._memory.write_u8(slot_offset + _SLOT_STATE_OFFSET, UPSTREAM_STATE_READY)
    channel._write_u64(_HEADER_HEAD_SEQUENCE_OFFSET, sequence)
    return True


def write_page_fault(channel: HostUpstreamChannel, *, index: int = 0, reason: str = "initialization_failed") -> None:
    from nexus_web.runtime.helper.page_faults import PAGE_FAULT_AREA_SIZE, PAGE_FAULT_SIZE

    record = bytearray(PAGE_FAULT_SIZE)
    struct.pack_into("<B7xQQIII4x", record, 0, 2, channel.epoch, index + 1, 7, 8, len(reason.encode("utf-8")))
    struct.pack_into("<QQ", record, 488, 1, 1)
    record[40:47] = b"surface"
    record[104:112] = b"document"
    record[232 : 232 + len(reason.encode("utf-8"))] = reason.encode("utf-8")
    channel._memory.write(channel.size - PAGE_FAULT_AREA_SIZE + index * PAGE_FAULT_SIZE, bytes(record))
