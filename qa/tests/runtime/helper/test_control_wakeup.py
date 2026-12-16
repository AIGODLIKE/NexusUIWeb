"""Coverage for the macOS FIFO and Windows pipe control transports.

Both platforms keep a bounded background writer for each helper process. The optional
Windows wakeup event remains a non-secret synchronization hint only: signaling
it cannot inject a command because commands stay authenticated and sequence checked.
"""

from __future__ import annotations

import ctypes
import errno
import os
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest

from nexus_web.cef import commands as commands_module
from nexus_web.cef import control as control_module
from nexus_web.cef import windows_lifecycle
from nexus_web.cef.args import helper_command
from nexus_web.cef.commands import request_helper_pointer_input, request_helper_quit
from nexus_web.cef.control import (
    close_helper_control_writer,
    helper_control_fifo,
    helper_control_write_error,
    macos_control_transport_snapshot,
    register_windows_control_pipe_writer,
    reset_helper_control_fifo,
    write_helper_control_line,
)
from nexus_web.cef.launcher import _windows_launch_handles
from nexus_web.cef.protocol import HelperPointerCommand
from nexus_web.contracts.availability import WebHelperStatus
from nexus_web.identity.paths import WebHelperDataPaths
from nexus_web.runtime.helper import process_handles
from nexus_web.runtime.helper.lifecycle import HelperLifecycle
from nexus_web.runtime.helper.state import SurfaceBinding
from qa.tests.runtime._runtime_fixtures import (
    _available_runtime_package,
    _config,
    _helper_paths,
    _ignore_thread_cancel,
    _ignore_windows_handle,
    _record_pipe_writes,
)
from qa.tests.runtime.helper._helper_component_fixtures import _surface

_HELPER_SRC = Path("nexus_web/cef/helper_src/windows/runtime/src")
_TEST_MACOS_O_NONBLOCK = 1 << 20
_TEST_MACOS_O_CLOEXEC = 1 << 21


def _select_macos_control_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control_module, "is_macos", lambda: True)
    monkeypatch.setattr(control_module, "is_windows", lambda: False)
    monkeypatch.setattr(control_module, "_macos_o_nonblock", lambda: _TEST_MACOS_O_NONBLOCK)
    monkeypatch.setattr(control_module, "_macos_o_cloexec", lambda: _TEST_MACOS_O_CLOEXEC)


def _select_windows_control_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(control_module, "is_macos", lambda: False)
    monkeypatch.setattr(control_module, "is_windows", lambda: True)


def _ignore_pipe_write(_handle: int, _payload: bytes, *, progress: Callable[[], None] | None = None) -> None:
    if progress is not None:
        progress()


def _ignore_macos_fd(_fd: int) -> None:
    return


def _ignore_macos_mkfifo(_path: Path, _mode: int) -> None:
    return


def _fake_macos_open(_path: Path, _flags: int) -> int:
    return 41


def _fake_pipe_buf(_fd: int, _name: int | str) -> int:
    return 4096


def _writer_with_queue(payloads: tuple[bytes, ...]) -> control_module.ControlPipeWriter:
    writer = object.__new__(control_module.ControlPipeWriter)
    writer.path = Path("helper-control.txt")
    writer.handle = 4242
    writer._fifo_fd = None
    writer._macos_state = None
    writer._queue = deque((payload, b" move " in payload, None) for payload in payloads)
    writer._queued_bytes = sum(len(payload) for payload in payloads)
    writer._inflight = b""
    writer._progress_at = 0.0
    writer._closed = False
    writer._write_error = None
    writer._condition = threading.Condition()
    writer._thread = threading.Thread()
    return writer


def _write_macos_payload(paths: WebHelperDataPaths, line: str, *, coalescible: bool) -> None:
    path = helper_control_fifo(paths)
    control_module._write_macos_recorded(
        path,
        line.encode("utf-8"),
        coalescible=coalescible,
        fd=41,
        state=control_module._macos_control_transport_state(path),
    )


# --- macOS FIFO transactions ------------------------------------------------


def test_macos_control_writer_reuses_descriptor_and_closes_on_shutdown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opened: list[tuple[Path, int]] = []
    written: list[bytes] = []
    closed: list[int] = []
    delivered = threading.Event()

    def record_open(path: Path, flags: int) -> int:
        opened.append((path, flags))
        return 41

    def record_write(_fd: int, payload: bytes | bytearray | memoryview) -> int:
        written.append(bytes(payload))
        if len(written) == 2:
            delivered.set()
        return len(payload)

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", record_open)
    monkeypatch.setattr(control_module.os, "write", record_write)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    monkeypatch.setattr(control_module.os, "close", closed.append)
    helper_paths = _helper_paths(tmp_path)

    write_helper_control_line(helper_paths, "v2 1 surface key first\n", coalescible=False)
    writer = control_module._CONTROL_WRITERS[helper_control_fifo(helper_paths)]
    try:
        write_helper_control_line(helper_paths, "v2 2 surface key second\n", coalescible=False)
        assert delivered.wait(timeout=1.0)
    finally:
        close_helper_control_writer(helper_paths)
        writer._thread.join(timeout=1.0)

    assert not writer._thread.is_alive()
    assert len(opened) == 1
    assert written == [b"v2 1 surface key first\n", b"v2 2 surface key second\n"]
    assert closed == [41]
    for _path, flags in opened:
        assert flags & _TEST_MACOS_O_NONBLOCK
        assert flags & _TEST_MACOS_O_CLOEXEC


def test_macos_move_backpressure_returns_without_waiting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    select_calls = 0

    def blocked_write(_fd: int, _payload: memoryview) -> int:
        raise BlockingIOError(errno.EAGAIN, "busy")

    def select_ready(*_args: object) -> tuple[tuple[object, ...], tuple[int, ...], tuple[object, ...]]:
        nonlocal select_calls
        select_calls += 1
        return ((), (41,), ())

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", _fake_macos_open)
    monkeypatch.setattr(control_module.os, "write", blocked_write)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    monkeypatch.setattr(control_module.os, "close", _ignore_macos_fd)
    monkeypatch.setattr(control_module.select, "select", select_ready)
    helper_paths = _helper_paths(tmp_path)

    with pytest.raises(OSError) as error:
        _write_macos_payload(helper_paths, "v2 1 surface move 1 1\n", coalescible=True)

    assert error.value.errno == errno.EAGAIN
    assert select_calls == 0
    snapshot = macos_control_transport_snapshot(helper_paths)
    assert snapshot.failed_writes == 1
    assert snapshot.reliable_failures == 0
    assert snapshot.dropped_coalescible_writes == 1


def test_macos_coalescible_transport_error_is_not_a_reliable_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def tiny_pipe_buf(_fd: int) -> int:
        return 1

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", _fake_macos_open)
    monkeypatch.setattr(control_module, "_macos_pipe_buf", tiny_pipe_buf)
    monkeypatch.setattr(control_module.os, "close", _ignore_macos_fd)
    helper_paths = _helper_paths(tmp_path)

    with pytest.raises(OSError) as error:
        _write_macos_payload(helper_paths, "v2 1 surface move 1 1\n", coalescible=True)

    assert error.value.errno == errno.EOVERFLOW
    snapshot = macos_control_transport_snapshot(helper_paths)
    assert snapshot.failed_writes == 1
    assert snapshot.reliable_failures == 0
    assert snapshot.dropped_coalescible_writes == 0


def test_macos_barrier_move_waits_and_preserves_order(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    writes = 0
    select_calls = 0

    def write_after_backpressure(_fd: int, payload: memoryview) -> int:
        nonlocal writes
        writes += 1
        if writes == 1:
            raise BlockingIOError(errno.EAGAIN, "busy")
        return len(payload)

    def select_ready(*_args: object) -> tuple[tuple[object, ...], tuple[int, ...], tuple[object, ...]]:
        nonlocal select_calls
        select_calls += 1
        return ((), (41,), ())

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", _fake_macos_open)
    monkeypatch.setattr(control_module.os, "write", write_after_backpressure)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    monkeypatch.setattr(control_module.os, "close", _ignore_macos_fd)
    monkeypatch.setattr(control_module.select, "select", select_ready)

    _write_macos_payload(
        _helper_paths(tmp_path),
        "v2 1 surface move 1 1\n",
        coalescible=False,
    )

    assert writes == 2
    assert select_calls == 1


def test_macos_writer_requires_endpoint_reset_after_fatal_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    opens: list[int] = []
    closed: list[int] = []
    writes = 0
    delivered = threading.Event()

    def record_open(_path: Path, _flags: int) -> int:
        opens.append(41)
        return 41

    def fail_once(_fd: int, payload: bytes | bytearray | memoryview) -> int:
        nonlocal writes
        writes += 1
        if writes == 1:
            raise OSError(errno.EPIPE, "stale control endpoint")
        delivered.set()
        return len(payload)

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", record_open)
    monkeypatch.setattr(control_module.os, "write", fail_once)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    monkeypatch.setattr(control_module.os, "close", closed.append)
    monkeypatch.setattr(control_module, "_macos_mkfifo", _ignore_macos_mkfifo)
    helper_paths = _helper_paths(tmp_path)

    write_helper_control_line(helper_paths, "v2 1 surface key first\n", coalescible=False)
    writer = control_module._CONTROL_WRITERS[helper_control_fifo(helper_paths)]
    writer._thread.join(timeout=1.0)
    assert not writer._thread.is_alive()
    with pytest.raises(OSError) as error:
        write_helper_control_line(helper_paths, "v2 2 surface key second\n", coalescible=False)
    assert error.value.errno == errno.EPIPE
    assert writes == 1
    snapshot = macos_control_transport_snapshot(helper_paths)
    assert snapshot.attempted_writes == 1
    assert snapshot.successful_writes == 0
    assert snapshot.failed_writes == 1
    assert snapshot.reliable_failures == 1
    assert snapshot.last_attempted_sequence == 1
    assert snapshot.last_attempted_kind == "key"
    assert snapshot.last_error_errno == errno.EPIPE
    reset_helper_control_fifo(helper_paths)
    write_helper_control_line(helper_paths, "v2 2 surface key second\n", coalescible=False)
    replacement = control_module._CONTROL_WRITERS[helper_control_fifo(helper_paths)]
    try:
        assert delivered.wait(timeout=1.0)
    finally:
        close_helper_control_writer(helper_paths)
        replacement._thread.join(timeout=1.0)
    assert not replacement._thread.is_alive()
    assert opens == [41, 41]
    assert closed == [41, 41]
    restarted = macos_control_transport_snapshot(helper_paths)
    assert restarted.generation == snapshot.generation + 1
    assert restarted.successful_writes == 1
    assert restarted.failed_writes == 0
    assert restarted.last_successful_sequence == 2


def test_macos_reliable_partial_write_completes_same_transaction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chunks: list[bytes] = []

    def partial_write(_fd: int, payload: bytes | bytearray | memoryview) -> int:
        chunk = bytes(payload[:2])
        chunks.append(chunk)
        return len(chunk)

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", _fake_macos_open)
    monkeypatch.setattr(control_module.os, "write", partial_write)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    monkeypatch.setattr(control_module.os, "close", _ignore_macos_fd)
    payload = "v2 1 surface key reliable\n"

    _write_macos_payload(_helper_paths(tmp_path), payload, coalescible=False)

    assert b"".join(chunks) == payload.encode("utf-8")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS FIFO lifecycle coverage")
def test_macos_writer_reset_uses_replaced_fifo(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    path = reset_helper_control_fifo(helper_paths)
    old_anchor = os.open(
        path,
        os.O_RDWR | control_module._macos_o_nonblock() | control_module._macos_o_cloexec(),
    )
    new_anchor = -1
    try:
        write_helper_control_line(helper_paths, "v2 1 surface key first\n", coalescible=False)
        assert control_module.select.select([old_anchor], [], [], 1.0)[0]
        assert os.read(old_anchor, 4096) == b"v2 1 surface key first\n"

        old_writer = control_module._CONTROL_WRITERS[path]
        reset_helper_control_fifo(helper_paths)
        old_writer._thread.join(timeout=1.0)
        assert not old_writer._thread.is_alive()
        new_anchor = os.open(
            path,
            os.O_RDWR | control_module._macos_o_nonblock() | control_module._macos_o_cloexec(),
        )
        write_helper_control_line(helper_paths, "v2 2 surface key second\n", coalescible=False)
        assert control_module.select.select([new_anchor], [], [], 1.0)[0]

        with pytest.raises(BlockingIOError):
            os.read(old_anchor, 4096)
        assert os.read(new_anchor, 4096) == b"v2 2 surface key second\n"
    finally:
        writer = control_module._CONTROL_WRITERS.get(path)
        close_helper_control_writer(helper_paths)
        if writer is not None:
            writer._thread.join(timeout=1.0)
        if new_anchor >= 0:
            os.close(new_anchor)
        os.close(old_anchor)


def test_macos_control_reset_starts_fresh_diagnostic_generation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module, "_macos_mkfifo", _ignore_macos_mkfifo)
    helper_paths = _helper_paths(tmp_path)

    reset_helper_control_fifo(helper_paths)
    first = macos_control_transport_snapshot(helper_paths)
    reset_helper_control_fifo(helper_paths)
    second = macos_control_transport_snapshot(helper_paths)

    assert first.generation >= 1
    assert second.generation == first.generation + 1
    assert second.attempted_writes == 0


def test_macos_control_reset_does_not_wait_for_old_descriptor(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    write_started = threading.Event()
    release_write = threading.Event()
    reset_endpoint = threading.Event()
    failures: list[Exception] = []

    def blocking_write(_fd: int, payload: bytes | bytearray | memoryview) -> int:
        write_started.set()
        if not release_write.wait(timeout=1.0):
            raise TimeoutError("test did not release macOS FIFO write")
        return len(payload)

    def record_mkfifo(_path: Path, _mode: int) -> None:
        reset_endpoint.set()

    def reset_control(helper_paths: WebHelperDataPaths) -> None:
        try:
            reset_helper_control_fifo(helper_paths)
        except Exception as exc:
            failures.append(exc)

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", _fake_macos_open)
    monkeypatch.setattr(control_module.os, "write", blocking_write)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    monkeypatch.setattr(control_module.os, "close", _ignore_macos_fd)
    monkeypatch.setattr(control_module, "_macos_mkfifo", record_mkfifo)
    helper_paths = _helper_paths(tmp_path)
    write_helper_control_line(helper_paths, "v2 1 surface key first\n", coalescible=False)
    writer = control_module._CONTROL_WRITERS[helper_control_fifo(helper_paths)]
    resetter = threading.Thread(target=reset_control, args=(helper_paths,))

    assert write_started.wait(timeout=1.0)
    resetter.start()
    assert reset_endpoint.wait(timeout=1.0)
    release_write.set()
    writer._thread.join(timeout=1.0)
    resetter.join(timeout=1.0)

    assert not writer._thread.is_alive()
    assert writer._closed
    assert not resetter.is_alive()
    assert reset_endpoint.is_set()
    assert failures == []


# --- cross-platform command policy -----------------------------------------


def test_macos_queue_does_not_block_host_and_old_writer_cannot_use_replaced_fifo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    started, release = threading.Event(), threading.Event()
    written: list[bytes] = []

    def blocked_write(_fd: int, payload: memoryview) -> int:
        started.set()
        assert release.wait(timeout=2.0)
        written.append(bytes(payload))
        return len(payload)

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", _fake_macos_open)
    monkeypatch.setattr(control_module.os, "write", blocked_write)
    monkeypatch.setattr(control_module.os, "close", _ignore_macos_fd)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    monkeypatch.setattr(control_module, "_macos_mkfifo", _ignore_macos_mkfifo)
    paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(paths)
    write_helper_control_line(paths, "v2 1 - status\n")
    writer = control_module._CONTROL_WRITERS[helper_control_fifo(paths)]
    try:
        assert started.wait(timeout=1.0)
        write_helper_control_line(paths, "v2 2 - create_surface payload\n")
        reset_helper_control_fifo(paths)
        assert writer._closed
    finally:
        release.set()
        writer._thread.join(timeout=2.0)
    assert not writer._thread.is_alive()
    assert written == [b"v2 1 - status\n"]
    assert macos_control_transport_snapshot(paths).successful_writes == 0


def test_failed_background_write_stops_the_helper_without_another_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Process:
        pid = 4242
        exit_code: int | None = None

        def poll(self) -> int | None:
            return self.exit_code

    def failed_write(_fd: int, _payload: memoryview) -> int:
        raise OSError(errno.EPIPE, "background write failed")

    _select_macos_control_mode(monkeypatch)
    monkeypatch.setattr(control_module.os, "open", _fake_macos_open)
    monkeypatch.setattr(control_module.os, "write", failed_write)
    monkeypatch.setattr(control_module.os, "close", _ignore_macos_fd)
    monkeypatch.setattr(control_module.os, "fpathconf", _fake_pipe_buf, raising=False)
    paths = _helper_paths(tmp_path)
    lifecycle = HelperLifecycle(runtime_id="runtime.main")
    process = Process()
    lifecycle._state.process = cast("subprocess.Popen[bytes]", process)
    lifecycle._state.status = WebHelperStatus.RUNNING
    lifecycle._state.helper_paths = paths
    lifecycle._state.launch_config = _config(paths)
    surface = _surface("surface.main")
    lifecycle._surfaces._bindings[surface.surface_id] = SurfaceBinding(
        launch=surface,
        browser_state_key="browser.main",
        state="close_pending",
        process_pid=process.pid,
    )
    try:
        write_helper_control_line(paths, "v2 1 surface.main js64 eAo=\n")
        writer = control_module._CONTROL_WRITERS[helper_control_fifo(paths)]
        writer._thread.join(timeout=1.0)
        assert not writer._thread.is_alive()
        stopping = lifecycle.describe()
        assert stopping.status is WebHelperStatus.STOPPING
        assert "background write failed" in stopping.message
        assert lifecycle.has_surface(surface.surface_id)
        reopening = lifecycle.ensure_running(_available_runtime_package(tmp_path))
        assert reopening.status is WebHelperStatus.STOPPING
        assert reopening.pid == process.pid
        process.exit_code = 0
        stopped = lifecycle.describe()
        assert stopped.pid is None
        assert "background write failed" in stopped.message
        assert not lifecycle.has_surface(surface.surface_id)
    finally:
        close_helper_control_writer(paths)


def test_control_queue_never_coalesces_a_delivery_barrier() -> None:
    barrier = b"v2 1 surface move 1 1\n"
    writer = _writer_with_queue(())
    assert writer._enqueue_payload(barrier, coalescible=False)
    assert writer._enqueue_payload(b"v2 2 surface move 2 2\n", coalescible=True)
    assert len(writer._queue) == 2


def test_pointer_move_command_selects_transient_or_barrier_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coalescible_calls: list[bool | None] = []

    def record_write(_paths: object, _line: str, *, coalescible: bool | None = None) -> None:
        coalescible_calls.append(coalescible)

    monkeypatch.setattr(commands_module, "write_helper_control_line", record_write)
    command = HelperPointerCommand(
        sequence=1,
        surface_id="surface",
        kind="move",
        x=1,
        y=2,
        delta_x=0,
        delta_y=0,
        button=0,
        buttons=1,
        modifiers=0,
        click_count=1,
    )

    request_helper_pointer_input(_config(_helper_paths(tmp_path)), command)
    request_helper_pointer_input(
        _config(_helper_paths(tmp_path)),
        command,
        transient_backpressure=False,
    )

    assert coalescible_calls == [True, False]


# --- Windows hot-path writer ------------------------------------------------


def test_windows_control_writer_reuses_append_handle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _select_windows_control_mode(monkeypatch)
    writes: list[bytes] = []
    closed: list[int] = []
    monkeypatch.setattr(control_module, "write_windows_pipe", _record_pipe_writes(writes))
    monkeypatch.setattr(control_module, "close_windows_handle", closed.append)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    path = helper_control_fifo(helper_paths)

    try:
        register_windows_control_pipe_writer(helper_paths, 4242)
        write_helper_control_line(helper_paths, "first\n")
        writer = control_module._CONTROL_WRITERS[path]

        write_helper_control_line(helper_paths, "second\n")

        _wait_for_writes(writes, count=2)
        assert writes == [b"first\n", b"second\n"]
        assert not path.exists()
        assert writer.handle == 4242
    finally:
        close_helper_control_writer(helper_paths)
    assert 4242 in closed


def test_reset_helper_control_fifo_closes_cached_windows_writer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _select_windows_control_mode(monkeypatch)
    closed: list[int] = []
    monkeypatch.setattr(control_module, "write_windows_pipe", _ignore_pipe_write)
    monkeypatch.setattr(control_module, "close_windows_handle", closed.append)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    helper_paths = _helper_paths(tmp_path)
    reset_helper_control_fifo(helper_paths)
    path = helper_control_fifo(helper_paths)

    register_windows_control_pipe_writer(helper_paths, 4343)
    writer = control_module._CONTROL_WRITERS[path]

    reset_helper_control_fifo(helper_paths)

    assert writer._closed
    assert not path.exists()
    assert path not in control_module._CONTROL_WRITERS
    assert 4343 in closed


def test_stalled_windows_writer_keeps_its_handle_through_close_and_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _select_windows_control_mode(monkeypatch)
    entered_write = threading.Event()
    resume_write = threading.Event()
    new_write_done = threading.Event()
    closed: list[int] = []
    cancelled: list[int | None] = []
    writes: list[tuple[int, bytes]] = []
    old_handle, new_handle = 4343, 4344

    def write_file(
        handle: wintypes.HANDLE,
        buffer: ctypes.Array[ctypes.c_char],
        length: wintypes.DWORD,
        written: ctypes.c_void_p,
        _overlapped: None,
    ) -> bool:
        handle_value = int(handle.value or 0)
        if handle_value == old_handle:
            # Pause at the syscall boundary, after the last stop check.
            entered_write.set()
            assert resume_write.wait(timeout=5)
        writes.append((handle_value, buffer.raw[: length.value]))
        ctypes.cast(written, ctypes.POINTER(wintypes.DWORD)).contents.value = length.value
        if handle_value == new_handle:
            new_write_done.set()
        return True

    monkeypatch.setattr(windows_lifecycle, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(windows_lifecycle, "_kernel32", lambda: SimpleNamespace(WriteFile=write_file))
    monkeypatch.setattr(control_module, "close_windows_handle", closed.append)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", cancelled.append)
    monkeypatch.setattr(control_module, "_WINDOWS_CONTROL_THREAD_JOIN_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(control_module, "_WINDOWS_CONTROL_CANCEL_INTERVAL_SECONDS", 0.01)
    paths = _helper_paths(tmp_path)
    path = helper_control_fifo(paths)

    register_windows_control_pipe_writer(paths, old_handle)
    old_writer = control_module._CONTROL_WRITERS[path]
    try:
        write_helper_control_line(paths, "x" * 0x4000 + "\n")
        assert entered_write.wait(timeout=2)
        write_helper_control_line(paths, "discard on close\n")
        close_helper_control_writer(paths)
        assert old_writer._thread.is_alive()
        assert not closed
        assert len(cancelled) >= 2
        with pytest.raises(OSError) as exc:
            write_helper_control_line(paths, "reject after close\n")
        assert exc.value.errno == errno.ENOTCONN

        register_windows_control_pipe_writer(paths, new_handle)
        write_helper_control_line(paths, "new channel\n")
        assert new_write_done.wait(timeout=2)
        cancellation_count = len(cancelled)
        assert helper_control_write_error(paths) is None
        assert len(cancelled) == cancellation_count + 1
        assert not closed

        resume_write.set()
        old_writer._thread.join(timeout=2)
        assert not old_writer._thread.is_alive()
        assert closed == [old_handle]
        assert writes == [(new_handle, b"new channel\n"), (old_handle, b"x" * 0x4000)]
    finally:
        resume_write.set()
        old_writer._thread.join(timeout=2)
        close_helper_control_writer(paths)
    close_helper_control_writer(paths)
    assert closed == [old_handle, new_handle]


def test_windows_writer_start_failure_releases_each_pipe_handle_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _select_windows_control_mode(monkeypatch)
    closed: list[int] = []

    def fail_start(_thread: threading.Thread) -> None:
        raise RuntimeError("thread cannot start")

    monkeypatch.setattr(threading.Thread, "start", fail_start)
    monkeypatch.setattr(process_handles, "os", SimpleNamespace(name="nt"))
    monkeypatch.setattr(process_handles, "create_control_pipe", lambda: (4241, 4242))
    monkeypatch.setattr(process_handles, "close_windows_handle", closed.append)
    monkeypatch.setattr(control_module, "close_windows_handle", closed.append)
    paths = _helper_paths(tmp_path)
    handles = process_handles.HelperProcessHandles()

    with pytest.raises(OSError, match="thread cannot start"):
        handles.open_control_pipe(paths)

    assert helper_control_fifo(paths) not in control_module._CONTROL_WRITERS
    handles.close_control_pipe(paths)
    assert closed == [4242, 4241]


def test_windows_control_writer_only_coalesces_tail_pointer_moves() -> None:
    old_move = b"v2 1 surface move 1 1\n"
    reliable_click = b"v2 2 surface mouse_down 1\n"
    new_move = b"v2 3 surface move 2 2\n"
    writer = _writer_with_queue((old_move, reliable_click))
    writer._queued_bytes = control_module._WINDOWS_CONTROL_QUEUE_MAX_BYTES

    assert not writer._enqueue_payload(new_move, coalescible=True)

    assert tuple(item[0] for item in writer._queue) == (old_move, reliable_click)
    assert writer._queued_bytes == control_module._WINDOWS_CONTROL_QUEUE_MAX_BYTES


def test_windows_control_writer_replaces_tail_pointer_move() -> None:
    reliable_click = b"v2 1 surface mouse_down 1\n"
    old_move = b"v2 2 surface move 1 1\n"
    new_move = b"v2 3 surface move 2 2\n"
    writer = _writer_with_queue((reliable_click, old_move))
    writer._queue[-1] = (old_move, True, 4242)

    assert writer._enqueue_payload(new_move, coalescible=True)

    assert tuple(item[0] for item in writer._queue) == (reliable_click, new_move)
    assert writer._queue[-1][2] == 4242
    assert writer._queued_bytes == len(reliable_click) + len(new_move)


def test_fault_acknowledgements_are_ordered_despite_transient_backpressure() -> None:
    writer = _writer_with_queue(())
    lines = (
        "v2 1 surface move 1 1\n",
        "v2 2 surface ack_page_fault 42 1 ZG9jMQ==\n",
        "v2 3 surface ack_page_fault 42 2 ZG9jMg==\n",
        "v2 4 surface move 2 2\n",
    )
    for line in lines:
        writer.write_line(line, coalescible=True)

    assert tuple(item[0] for item in writer._queue) == tuple(line.encode() for line in lines)
    assert writer._queued_bytes == sum(len(line) for line in lines)


def test_pointer_moves_do_not_replace_another_surface_move() -> None:
    first = b"v2 1 surface.first move 1 1\n"
    second = b"v2 2 surface.second move 2 2\n"
    writer = _writer_with_queue((first,))

    writer.write_line(second.decode(), coalescible=True)

    assert tuple(item[0] for item in writer._queue) == (first, second)
    assert writer._queued_bytes == len(first) + len(second)


def test_register_windows_control_pipe_removes_legacy_control_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _select_windows_control_mode(monkeypatch)
    monkeypatch.setattr(control_module, "write_windows_pipe", _ignore_pipe_write)
    monkeypatch.setattr(control_module, "close_windows_handle", _ignore_windows_handle)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    helper_paths = _helper_paths(tmp_path)
    helper_paths.control_dir.mkdir(parents=True, exist_ok=True)
    legacy_file = helper_control_fifo(helper_paths)
    legacy_file.write_text("old\n", encoding="utf-8")

    try:
        register_windows_control_pipe_writer(helper_paths, 4545)

        assert not legacy_file.exists()
    finally:
        close_helper_control_writer(helper_paths)


# --- host-side wiring -------------------------------------------------------


def test_control_event_handle_is_delivered_on_command_line(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    with_event = helper_command(_config(helper_paths, control_event_handle=4242))
    without_event = helper_command(_config(helper_paths))
    assert "--nexus-web-ui-control-event-handle=4242" in with_event
    assert not any(arg.startswith("--nexus-web-ui-control-event-handle=") for arg in without_event)


def test_control_pipe_handle_is_delivered_on_command_line(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    with_pipe = helper_command(_config(helper_paths, control_pipe_read_handle=5252))
    without_pipe = helper_command(_config(helper_paths))
    assert "--nexus-web-ui-control-handle=5252" in with_pipe
    assert not any(arg.startswith("--nexus-web-ui-control-fifo=") for arg in with_pipe)
    assert not any(arg.startswith("--nexus-web-ui-control-handle=") for arg in without_pipe)
    if os.name == "nt":
        assert not any(arg.startswith("--nexus-web-ui-control-fifo=") for arg in without_pipe)
    else:
        assert any(arg.startswith("--nexus-web-ui-control-fifo=") for arg in without_pipe)


def test_control_handles_join_inherited_handle_list(tmp_path: Path) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(
        helper_paths,
        control_event_handle=4242,
        control_pipe_read_handle=5252,
        key_section_handle=99,
        upstream_handle=77,
    )
    handles = _windows_launch_handles(config)
    # The child must inherit the pipe read end, event and upstream mapping alongside the key section.
    assert 4242 in handles
    assert 5252 in handles
    assert 77 in handles
    assert _windows_launch_handles(_config(helper_paths)) == []


def test_control_command_signals_wakeup_event_after_pipe_write(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    helper_paths = _helper_paths(tmp_path)
    events: list[tuple[str, object]] = []
    entered_write = threading.Event()
    release_write = threading.Event()
    signaled_done = threading.Event()

    def record_pipe_write(
        _handle: int,
        payload: bytes,
        *,
        progress: Callable[[], None] | None = None,
    ) -> None:
        if progress is not None:
            progress()
        entered_write.set()
        assert release_write.wait(timeout=2.0)
        events.append(("write", payload))

    def record_signal(handle: int | None) -> None:
        events.append(("signal", handle))
        signaled_done.set()

    _select_windows_control_mode(monkeypatch)
    monkeypatch.setattr(control_module, "write_windows_pipe", record_pipe_write)
    monkeypatch.setattr(control_module, "close_windows_handle", _ignore_windows_handle)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    monkeypatch.setattr(control_module, "signal_control_wakeup_event", record_signal)

    register_windows_control_pipe_writer(helper_paths, 4243)
    config = _config(helper_paths, control_event_handle=4242)
    try:
        assert request_helper_quit(config, sequence=5).ok
        assert entered_write.wait(timeout=2.0)
        # Main thread returned while pipe write is still in flight; wakeup event
        # must NOT be signaled before write_windows_pipe completes.
        assert events == []

        release_write.set()
        assert signaled_done.wait(timeout=2.0)
        assert events == [("write", b"v2 5 - quit\n"), ("signal", 4242)]
        assert not helper_control_fifo(helper_paths).exists()
    finally:
        release_write.set()
        close_helper_control_writer(helper_paths)


def test_control_command_signal_is_noop_without_event(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    helper_paths = _helper_paths(tmp_path)
    signaled: list[int | None] = []
    writes: list[bytes] = []
    signaled_done = threading.Event()

    def record_signal(handle: int | None) -> None:
        signaled.append(handle)
        signaled_done.set()

    _select_windows_control_mode(monkeypatch)
    monkeypatch.setattr(control_module, "write_windows_pipe", _record_pipe_writes(writes))
    monkeypatch.setattr(control_module, "close_windows_handle", _ignore_windows_handle)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    monkeypatch.setattr(control_module, "signal_control_wakeup_event", record_signal)

    register_windows_control_pipe_writer(helper_paths, 4243)
    try:
        assert request_helper_quit(_config(helper_paths), sequence=5).ok
        assert signaled_done.wait(timeout=2.0)
        # No event delivered: the pipe reader still receives the command, and the
        # uniform signal chokepoint is invoked once with None after the write.
        assert writes == [b"v2 5 - quit\n"]
        assert signaled == [None]
    finally:
        close_helper_control_writer(helper_paths)


def test_closed_windows_writer_skips_wakeup_signal_after_inflight_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helper_paths = _helper_paths(tmp_path)
    signaled: list[int | None] = []
    entered_write = threading.Event()
    release_write = threading.Event()

    def slow_pipe_write(
        _handle: int,
        _payload: bytes,
        *,
        progress: Callable[[], None] | None = None,
    ) -> None:
        if progress is not None:
            progress()
        entered_write.set()
        assert release_write.wait(timeout=2.0)

    _select_windows_control_mode(monkeypatch)
    monkeypatch.setattr(control_module, "write_windows_pipe", slow_pipe_write)
    monkeypatch.setattr(control_module, "close_windows_handle", _ignore_windows_handle)
    monkeypatch.setattr(control_module, "cancel_synchronous_io_for_thread", _ignore_thread_cancel)
    monkeypatch.setattr(control_module, "signal_control_wakeup_event", signaled.append)
    monkeypatch.setattr(control_module, "_WINDOWS_CONTROL_THREAD_JOIN_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(control_module, "_WINDOWS_CONTROL_CANCEL_INTERVAL_SECONDS", 0.01)

    register_windows_control_pipe_writer(helper_paths, 4243)
    writer = control_module._CONTROL_WRITERS[helper_control_fifo(helper_paths)]
    try:
        assert request_helper_quit(_config(helper_paths, control_event_handle=4242), sequence=5).ok
        assert entered_write.wait(timeout=2.0)
        close_helper_control_writer(helper_paths)
        release_write.set()
        writer._thread.join(timeout=2.0)
        assert not writer._thread.is_alive()
        assert signaled == []
    finally:
        release_write.set()
        writer._thread.join(timeout=2.0)
        close_helper_control_writer(helper_paths)


# --- host ownership lifecycle (source-level) --------------------------------


def test_host_owns_control_event_for_helper_lifetime() -> None:
    owner = Path("nexus_web/runtime/helper/process_owner.py").read_text(encoding="utf-8")
    # Opened per launch, fail-open (perf-only, unlike the fail-closed key channel).
    assert "control_event_handle = self._handles.open_control_event()" in owner
    assert "control_event_handle=control_event_handle," in owner
    # Kept open across launch (the host keeps signaling it) and released only with
    # the rest of the process handles when the helper stops/exits.
    transfer_release = owner.split("def _launch_and_release_transfer_handles", maxsplit=1)[1].split(
        "def _apply_launch_result",
        maxsplit=1,
    )[0]
    assert "close_control_event" not in transfer_release
    assert "self._handles.close_control_event()" in owner


def test_host_owns_control_pipe_for_helper_lifetime() -> None:
    owner = Path("nexus_web/runtime/helper/process_owner.py").read_text(encoding="utf-8")
    assert "control_pipe_read_handle = self._handles.open_control_pipe(helper_paths)" in owner
    assert "control_pipe_read_handle=handles.control_pipe_read_handle," in owner
    assert "self._handles.close_control_pipe_read()" in owner
    assert "self._handles.close_control_pipe(self._state.helper_paths)" in owner


# --- cross-language wire contract guards (helper C++) -----------------------


def test_helper_parses_control_event_switch() -> None:
    config = (_HELPER_SRC / "app/command_line_config.cc").read_text(encoding="utf-8")
    helper_config = (_HELPER_SRC / "contract/helper_config.h").read_text(encoding="utf-8")
    assert 'GetSwitchValue("nexus-web-ui-control-event-handle")' in config
    assert "std::uintptr_t control_event_handle = 0;" in helper_config


def test_helper_parses_control_pipe_switch() -> None:
    config = (_HELPER_SRC / "app/command_line_config.cc").read_text(encoding="utf-8")
    helper_config = (_HELPER_SRC / "contract/helper_config.h").read_text(encoding="utf-8")
    runtime = (_HELPER_SRC / "nexus_web_ui_runtime_windows.cpp").read_text(encoding="utf-8")
    assert 'GetSwitchValue("nexus-web-ui-control-handle")' in config
    assert "std::uintptr_t control_handle = 0;" in helper_config
    assert "options.control_handle == 0" in runtime
    assert "ClearHandleInheritance(options.control_handle)" in runtime


def test_helper_wakes_on_event_with_polling_fallback() -> None:
    runtime = (_HELPER_SRC / "runtime/helper_runtime.cc").read_text(encoding="utf-8")
    wait_owner = (_HELPER_SRC / "runtime/control_wait_registration.cc").read_text(encoding="utf-8")
    # The pipe reader drives the low-latency path...
    assert "control_reader_.Start" in runtime
    assert "OnControlPipeLinesAvailable" in runtime
    assert "ControlPipeDrainResult result = control_reader_.DrainLines()" in runtime
    # ...the event remains a harmless secondary wakeup path...
    assert "RegisterWaitForSingleObject(&candidate" in wait_owner
    assert "control_wakeup_wait_.Start" in runtime
    assert "&HelperRuntime::OnControlWakeupSignaled" in runtime
    # ...while a relaxed periodic poll stays as the safety net + lease check.
    assert "kControlPollFallbackMs" in runtime
    assert "CefPostDelayedTask(" in runtime
    # The off-thread callback only marshals a poll to the UI thread; it must not
    # drain the pipe directly off the thread-pool thread. Anchor on the
    # definition signature -- the bare name also appears in the wait registration.
    callback = runtime[runtime.index("VOID CALLBACK HelperRuntime::OnControlWakeupSignaled") :]
    callback = callback[: callback.index("void HelperRuntime::StopControlWakeupWait")]
    assert "CefPostTask(TID_UI" in callback
    assert "PollLines" not in callback and "control_server_" not in callback


def test_helper_stops_draining_after_finish() -> None:
    runtime = (_HELPER_SRC / "runtime/helper_runtime.cc").read_text(encoding="utf-8")
    drain = runtime[runtime.index("void HelperRuntime::DrainControlOnce") :]
    drain = drain[: drain.index("void HelperRuntime::PollControlChannel")]
    assert "if (finished_) {\n      break;\n    }" in drain
    assert "if (finished_) {\n    return;\n  }\n  ApplyPendingSurfaceGeometry();" in drain


def test_obsolete_windows_control_file_reader_is_removed() -> None:
    runtime_dir = _HELPER_SRC / "runtime"
    assert not (runtime_dir / "control_file_server.cc").exists()
    assert not (runtime_dir / "control_file_server.h").exists()


def test_helper_tears_down_wait_before_closing_event() -> None:
    runtime = (_HELPER_SRC / "runtime/helper_runtime.cc").read_text(encoding="utf-8")
    events = (_HELPER_SRC / "runtime/helper_runtime_events.cc").read_text(encoding="utf-8")
    wait_owner = (_HELPER_SRC / "runtime/control_wait_registration.cc").read_text(encoding="utf-8")
    teardown = runtime[runtime.index("void HelperRuntime::StopControlWakeupWait") :]
    teardown = teardown[: teardown.index("void HelperRuntime::HandleControlLine")]
    # Unregister (waiting for in-flight callbacks) strictly before closing the
    # event, so no callback can fire against a closed handle or freed object.
    owner_stop = wait_owner[wait_owner.index("bool ControlWaitRegistration::Stop()") :]
    assert owner_stop.index("UnregisterWaitEx(registration_, INVALID_HANDLE_VALUE)") < owner_stop.index(
        "event_.Reset()"
    )
    # The wait holds a self-reference so the off-thread callback can never AddRef a
    # destroyed runtime; it is dropped only after the wait is unregistered, via a
    # local so a final-reference release does not delete the object mid-method.
    assert "control_wait_self_ref_.swap(candidate_self_ref);" in runtime
    assert "self_ref.swap(control_wait_self_ref_)" in teardown
    assert teardown.index("control_wakeup_wait_.Stop()") < teardown.index("self_ref.swap(")
    # Funnelled through the single graceful chokepoint, with a destructor backstop.
    assert "StopControlWakeupWait();" in events  # Finish()
    assert "StopControlPipeReader();" in events  # Finish()
    assert "HelperRuntime::~HelperRuntime()" in runtime


def _wait_for_writes(writes: list[bytes], *, count: int) -> None:
    deadline = time.monotonic() + 1.0
    while len(writes) < count and time.monotonic() < deadline:
        time.sleep(0.01)
