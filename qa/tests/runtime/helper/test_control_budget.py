"""Control bytes remain charged through physical writes and recovery."""

from __future__ import annotations

import errno

import pytest

from nexus_web.cef import control as control_module
from qa.tests.runtime.helper.test_control_wakeup import _writer_with_queue


def _command(target: str, kind: str, size: int) -> bytes:
    header = f"v2 1 {target} {kind} ".encode()
    return header + b"x" * (size - len(header) - 1) + b"\n"


@pytest.mark.parametrize("macos_fifo", [False, True])
def test_inflight_write_counts_against_target_and_recovery_reserve(macos_fifo: bool) -> None:
    writer = _writer_with_queue(())
    writer._fifo_fd = 42 if macos_fifo else None
    writer._inflight = _command("a", "page_data", 128 * 1024)
    assert not writer._enqueue_payload(_command("a", "page_data", 100), coalescible=False)
    assert writer._enqueue_payload(_command("b", "page_data", 64 * 1024), coalescible=False)
    assert writer._enqueue_payload(_command("-", "upstream_consumed", 1024), coalescible=False)
    assert len(writer._inflight) == 128 * 1024


@pytest.mark.parametrize("macos_fifo", [False, True])
def test_ordinary_traffic_cannot_consume_reserved_recovery_bytes(macos_fifo: bool) -> None:
    writer = _writer_with_queue(tuple(_command(str(n), "page_data", 64 * 1024) for n in range(13)))
    writer._fifo_fd = 42 if macos_fifo else None
    assert writer._enqueue_payload(_command("0", "page_data", 64 * 1024), coalescible=False)
    assert not writer._enqueue_payload(_command("1", "page_data", 64 * 1024 + 1), coalescible=False)
    assert writer._enqueue_payload(_command("-", "upstream_consumed", 64 * 1024), coalescible=False)


def test_stalled_physical_write_expires_without_releasing_inflight_early(monkeypatch: pytest.MonkeyPatch) -> None:
    writer = _writer_with_queue((_command("b", "page_data", 100),))
    writer._inflight = _command("a", "page_data", 100)
    writer._progress_at = 10
    cancelled: list[int | None] = []
    monkeypatch.setattr(control_module.time, "monotonic", lambda: 15)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", cancelled.append)
    assert writer.failure_message() is not None
    assert writer._write_error is not None and writer._write_error.errno == errno.ETIMEDOUT
    assert writer._closed and not writer._queue and writer._inflight
    assert len(cancelled) == 1
    writer.failure_message()
    assert len(cancelled) == 1


@pytest.mark.parametrize("macos_fifo", [False, True])
def test_preload_has_one_bounded_bootstrap_slot_before_page_admission(macos_fifo: bool) -> None:
    writer = _writer_with_queue(())
    writer._fifo_fd = 42 if macos_fifo else None
    assert writer._enqueue_payload(_command("-", "prepare_preload", 768 * 1024), coalescible=False)
    assert not writer._enqueue_payload(_command("-", "prepare_preload", 100), coalescible=False)
    assert not writer._enqueue_payload(_command("a", "page_data", 100), coalescible=False)
    assert writer._enqueue_payload(_command("-", "ack_page_fault", 100), coalescible=False)
