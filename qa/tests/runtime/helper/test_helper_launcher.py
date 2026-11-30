"""Helper launcher ownership-transfer and rollback tests."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import cast

import pytest
from pytest import MonkeyPatch

from nexus_web.cef import launcher, windows_lifecycle
from nexus_web.cef.args import HelperLaunchConfig
from nexus_web.cef.helper_state import HelperStateIdentity
from nexus_web.cef.windows_lifecycle import WindowsKillOnCloseJob
from nexus_web.identity.paths import WebHelperDataPaths
from qa.tests.runtime._runtime_fixtures import _config, _helper_paths


class _RunningProcess:
    pid = 4321

    @staticmethod
    def poll() -> int | None:
        return None


class _ExitedProcess:
    pid = 4321

    @staticmethod
    def poll() -> int | None:
        return 7


class _NeverReapedProcess:
    pid = 4321

    def __init__(self, events: list[str]) -> None:
        self._events = events

    def poll(self) -> int | None:
        self._events.append("poll")
        return None

    def wait(self, timeout: float | None = None) -> int:
        self._events.append(f"wait:{timeout}")
        assert timeout is not None
        raise subprocess.TimeoutExpired(cmd="helper", timeout=timeout)

    def terminate(self) -> None:
        self._events.append("terminate")

    def kill(self) -> None:
        self._events.append("kill")


class _RecordingJob:
    def __init__(self, events: list[str]) -> None:
        self._events = events

    def close(self) -> None:
        self._events.append("job")

    def close_checked(self) -> None:
        self.close()


def _launch_context(config: HelperLaunchConfig) -> launcher._HelperLaunchContext:
    return launcher._HelperLaunchContext(
        command=(str(config.executable),),
        working_dir=str(config.package_path),
        environment={},
        log_handle=None,
    )


def _fixed_process_group_id(process: subprocess.Popen[bytes]) -> int:
    del process
    return 8765


def _no_process_group_id(process: subprocess.Popen[bytes]) -> None:
    del process
    return None


def _process_group_exited(process_group_id: int) -> bool:
    del process_group_id
    return False


@pytest.mark.parametrize("use_process_group", [False, True])
def test_terminate_helper_final_timeout_is_nonfatal(
    monkeypatch: MonkeyPatch,
    *,
    use_process_group: bool,
) -> None:
    events: list[str] = []
    process = cast("subprocess.Popen[bytes]", _NeverReapedProcess(events))
    force_signal = 9 if use_process_group else None

    def terminate_group(started: subprocess.Popen[bytes], *, signal_number: int) -> bool:
        assert started is process
        events.append(f"group:{signal_number}")
        return use_process_group

    monkeypatch.setattr(launcher, "terminate_process_group", terminate_group)
    monkeypatch.setattr(launcher, "posix_sigkill_signal", lambda: force_signal)

    assert launcher.terminate_helper(process, shutdown_timeout_seconds=0.0) is None
    assert events == (
        ["poll", "wait:0.0", f"group:{launcher.signal.SIGTERM}", "wait:1.0", "group:9", "wait:1.0", "poll"]
        if use_process_group
        else [
            "poll",
            "wait:0.0",
            f"group:{launcher.signal.SIGTERM}",
            "terminate",
            "wait:1.0",
            "kill",
            "wait:1.0",
            "poll",
        ]
    )


def test_posix_process_group_identity_survives_early_root_exit(monkeypatch: MonkeyPatch) -> None:
    process = cast("subprocess.Popen[bytes]", _ExitedProcess())

    monkeypatch.setattr(launcher, "is_posix", lambda: True)

    assert launcher._process_group_id(process) == process.pid


def test_pre_spawn_cleanup_errors_preserve_primary_failure_and_continue(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    context = _launch_context(_config(_helper_paths(tmp_path)))
    events: list[str] = []
    reports: list[str] = []

    def fail_log_close(launch_context: launcher._HelperLaunchContext) -> None:
        assert launch_context is context
        events.append("log")
        raise OSError("log close failed")

    def close_anchor(fd: int | None) -> None:
        assert fd == 91
        events.append("anchor")

    def report(
        category: str,
        error: BaseException,
        message: str,
        **kwargs: object,
    ) -> None:
        del error, kwargs
        assert category == "HelperLaunch"
        reports.append(message)

    monkeypatch.setattr(launcher, "_close_launch_log", fail_log_close)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)
    monkeypatch.setattr(launcher, "report_exception", report)

    result = launcher._launch_failure(context, "primary failure", control_anchor_fd=91)

    assert result.message == "primary failure Helper launch cleanup could not be fully confirmed."
    assert events == ["log", "anchor"]
    assert reports == ["failed to close helper launch log"]


@pytest.mark.parametrize("with_windows_job", [False, True])
def test_state_write_failure_rolls_back_all_launcher_owned_resources(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
    *,
    with_windows_job: bool,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    context = _launch_context(config)
    process = cast("subprocess.Popen[bytes]", _RunningProcess())
    events: list[str] = []

    def create_job(process_id: int) -> WindowsKillOnCloseJob | None:
        assert process_id == process.pid
        if not with_windows_job:
            return None
        return cast(WindowsKillOnCloseJob, _RecordingJob(events))

    def write_state(paths: WebHelperDataPaths, identity: HelperStateIdentity) -> None:
        assert paths == helper_paths
        assert identity.helper_pid == process.pid
        assert identity.helper_process_group == 8765
        raise OSError("disk full")

    def terminate(started: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int | None:
        assert started is process
        assert shutdown_timeout_seconds == 0.0
        events.append("terminate")
        return 0

    def close_anchor(fd: int | None) -> None:
        assert fd == 91
        events.append("anchor")

    monkeypatch.setattr(launcher, "_process_group_id", _fixed_process_group_id)
    monkeypatch.setattr(launcher, "process_group_is_alive", _process_group_exited)
    monkeypatch.setattr(launcher, "is_windows", lambda: False)
    monkeypatch.setattr(launcher, "create_kill_on_close_job_for_process", create_job)
    monkeypatch.setattr(launcher, "write_helper_state", write_state)
    monkeypatch.setattr(launcher, "terminate_helper", terminate)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)

    result = launcher._wait_for_helper_startup(
        config,
        context,
        process,
        control_anchor_fd=91,
        ready_timeout_seconds=0.0,
    )

    assert result.process is None
    assert result.windows_job is None
    assert result.control_anchor_fd is None
    assert result.message == "Nexus UI Web helper state could not be persisted: disk full"
    expected_events = ["job", "terminate", "anchor"] if with_windows_job else ["terminate", "anchor"]
    assert events == expected_events


def test_successful_state_write_transfers_resources_without_rollback(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    context = _launch_context(config)
    process = cast("subprocess.Popen[bytes]", _RunningProcess())
    events: list[str] = []
    job = cast(WindowsKillOnCloseJob, _RecordingJob(events))
    written_identities: list[HelperStateIdentity] = []

    def write_state(paths: WebHelperDataPaths, identity: HelperStateIdentity) -> None:
        assert paths == helper_paths
        written_identities.append(identity)

    def terminate(started: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int | None:
        del started, shutdown_timeout_seconds
        events.append("terminate")
        return 0

    def close_anchor(fd: int | None) -> None:
        del fd
        events.append("anchor")

    def create_job(process_id: int) -> WindowsKillOnCloseJob | None:
        assert process_id == process.pid
        return job

    monkeypatch.setattr(launcher, "_process_group_id", _fixed_process_group_id)
    monkeypatch.setattr(launcher, "process_group_is_alive", _process_group_exited)
    monkeypatch.setattr(launcher, "create_kill_on_close_job_for_process", create_job)
    monkeypatch.setattr(launcher, "write_helper_state", write_state)
    monkeypatch.setattr(launcher, "terminate_helper", terminate)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)

    result = launcher._wait_for_helper_startup(
        config,
        context,
        process,
        control_anchor_fd=91,
        ready_timeout_seconds=0.0,
    )

    assert result.process is process
    assert result.windows_job is job
    assert result.control_anchor_fd == 91
    assert len(written_identities) == 1
    assert written_identities[0].helper_process_group == 8765
    assert events == []


def test_early_process_exit_uses_the_same_rollback_order(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    context = _launch_context(config)
    process = cast("subprocess.Popen[bytes]", _ExitedProcess())
    events: list[str] = []
    job = cast(WindowsKillOnCloseJob, _RecordingJob(events))

    def terminate(started: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int | None:
        assert started is process
        assert shutdown_timeout_seconds == 0.0
        events.append("terminate")
        return 7

    def create_job(process_id: int) -> WindowsKillOnCloseJob | None:
        assert process_id == process.pid
        return job

    def close_anchor(fd: int | None) -> None:
        assert fd == 91
        events.append("anchor")

    monkeypatch.setattr(launcher, "_process_group_id", _fixed_process_group_id)
    monkeypatch.setattr(launcher, "process_group_is_alive", _process_group_exited)
    monkeypatch.setattr(launcher, "create_kill_on_close_job_for_process", create_job)
    monkeypatch.setattr(launcher, "terminate_helper", terminate)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)

    result = launcher._wait_for_helper_startup(
        config,
        context,
        process,
        control_anchor_fd=91,
        ready_timeout_seconds=0.1,
    )

    assert result.process is None
    assert result.exit_code == 7
    assert events == ["job", "terminate", "anchor"]


def test_job_creation_failure_rolls_back_and_returns_a_failed_launch_result(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    context = _launch_context(config)
    process = cast("subprocess.Popen[bytes]", _RunningProcess())
    events: list[str] = []

    def create_job(process_id: int) -> WindowsKillOnCloseJob | None:
        assert process_id == process.pid
        raise OSError("job creation failed")

    def terminate(started: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int | None:
        assert started is process
        assert shutdown_timeout_seconds == 0.0
        events.append("terminate")
        return 0

    def close_anchor(fd: int | None) -> None:
        assert fd == 91
        events.append("anchor")

    monkeypatch.setattr(launcher, "_process_group_id", _fixed_process_group_id)
    monkeypatch.setattr(launcher, "process_group_is_alive", _process_group_exited)
    monkeypatch.setattr(launcher, "is_windows", lambda: False)
    monkeypatch.setattr(launcher, "create_kill_on_close_job_for_process", create_job)
    monkeypatch.setattr(launcher, "terminate_helper", terminate)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)

    result = launcher._wait_for_helper_startup(
        config,
        context,
        process,
        control_anchor_fd=91,
        ready_timeout_seconds=0.0,
    )

    assert result.process is None
    assert result.message.endswith("failed before ownership transfer: job creation failed")
    assert events == ["terminate", "anchor"]


def test_secondary_rollback_errors_preserve_primary_failure_and_continue_cleanup(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    context = _launch_context(config)
    process = cast("subprocess.Popen[bytes]", _RunningProcess())
    events: list[str] = []
    reports: list[str] = []

    class _FailingJob:
        def close(self) -> None:
            events.append("job")
            raise OSError("job close failed")

        def close_checked(self) -> None:
            self.close()

    def create_job(process_id: int) -> WindowsKillOnCloseJob:
        assert process_id == process.pid
        return cast(WindowsKillOnCloseJob, _FailingJob())

    def write_state(paths: WebHelperDataPaths, identity: HelperStateIdentity) -> None:
        assert paths == helper_paths
        assert identity.helper_pid == process.pid
        raise OSError("disk full")

    def terminate(started: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int | None:
        assert started is process
        assert shutdown_timeout_seconds == 0.0
        events.append("terminate")
        raise subprocess.TimeoutExpired(cmd="helper", timeout=1.0)

    def close_anchor(fd: int | None) -> None:
        assert fd == 91
        events.append("anchor")
        raise OSError("anchor close failed")

    def stop_tree(process_id: int) -> bool:
        assert process_id == process.pid
        events.append("tree")
        return True

    def report(
        category: str,
        error: BaseException,
        message: str,
        **kwargs: object,
    ) -> None:
        del error, kwargs
        assert category == "HelperLaunch"
        reports.append(message)

    monkeypatch.setattr(launcher, "_process_group_id", _no_process_group_id)
    monkeypatch.setattr(launcher, "create_kill_on_close_job_for_process", create_job)
    monkeypatch.setattr(launcher, "write_helper_state", write_state)
    monkeypatch.setattr(launcher, "terminate_helper", terminate)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)
    monkeypatch.setattr(launcher, "is_windows", lambda: True)
    monkeypatch.setattr(launcher, "force_terminate_windows_process_tree", stop_tree)
    monkeypatch.setattr(launcher, "report_exception", report)

    result = launcher._wait_for_helper_startup(
        config,
        context,
        process,
        control_anchor_fd=91,
        ready_timeout_seconds=0.0,
    )

    assert result.process is None
    assert result.message.startswith("Nexus UI Web helper state could not be persisted: disk full")
    assert result.message.endswith("Helper launch cleanup could not be fully confirmed.")
    assert events == ["job", "tree", "terminate", "anchor"]
    assert reports == [
        "failed to close helper launch Job",
        "failed to confirm helper launch process exit",
        "failed to close helper launch control anchor",
    ]


def test_posix_rollback_force_stops_a_surviving_process_group(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    context = _launch_context(config)
    process = cast("subprocess.Popen[bytes]", _RunningProcess())
    group_liveness = iter((True, True, False))
    signals: list[tuple[int, int]] = []

    def no_job(process_id: int) -> None:
        del process_id
        return None

    def fail_state_write(paths: WebHelperDataPaths, identity: HelperStateIdentity) -> None:
        del paths, identity
        raise OSError("disk full")

    def terminate(started: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int:
        del started, shutdown_timeout_seconds
        return 0

    def close_anchor(fd: int | None) -> None:
        del fd

    def group_is_alive(process_group_id: int) -> bool:
        del process_group_id
        return next(group_liveness)

    def signal_group(process_group_id: int, *, signal_number: int) -> bool:
        signals.append((process_group_id, signal_number))
        return True

    def no_sleep(seconds: float) -> None:
        del seconds

    monkeypatch.setattr(launcher, "_process_group_id", _fixed_process_group_id)
    monkeypatch.setattr(launcher, "is_windows", lambda: False)
    monkeypatch.setattr(launcher, "create_kill_on_close_job_for_process", no_job)
    monkeypatch.setattr(launcher, "write_helper_state", fail_state_write)
    monkeypatch.setattr(launcher, "terminate_helper", terminate)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)
    monkeypatch.setattr(launcher, "process_group_is_alive", group_is_alive)
    monkeypatch.setattr(launcher, "posix_sigkill_signal", lambda: 9)
    monkeypatch.setattr(launcher, "signal_process_group", signal_group)
    monkeypatch.setattr(launcher.time, "sleep", no_sleep)

    result = launcher._wait_for_helper_startup(
        config,
        context,
        process,
        control_anchor_fd=91,
        ready_timeout_seconds=0.0,
    )

    assert result.message == "Nexus UI Web helper state could not be persisted: disk full"
    assert signals == [(8765, 9)]


def test_windows_rollback_without_job_uses_process_tree_fallback(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    helper_paths = _helper_paths(tmp_path)
    config = _config(helper_paths)
    context = _launch_context(config)
    process = cast("subprocess.Popen[bytes]", _RunningProcess())
    events: list[str] = []

    def no_job(process_id: int) -> None:
        del process_id
        return None

    def fail_state_write(paths: WebHelperDataPaths, identity: HelperStateIdentity) -> None:
        del paths, identity
        raise OSError("disk full")

    def stop_tree(process_id: int) -> bool:
        assert process_id == process.pid
        events.append("tree")
        return True

    def terminate(started: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int:
        assert started is process
        assert shutdown_timeout_seconds == 0.0
        events.append("terminate")
        return 0

    def close_anchor(fd: int | None) -> None:
        assert fd == 91
        events.append("anchor")

    monkeypatch.setattr(launcher, "_process_group_id", _no_process_group_id)
    monkeypatch.setattr(launcher, "create_kill_on_close_job_for_process", no_job)
    monkeypatch.setattr(launcher, "write_helper_state", fail_state_write)
    monkeypatch.setattr(launcher, "is_windows", lambda: True)
    monkeypatch.setattr(launcher, "force_terminate_windows_process_tree", stop_tree)
    monkeypatch.setattr(launcher, "terminate_helper", terminate)
    monkeypatch.setattr(launcher, "close_helper_control_anchor", close_anchor)

    result = launcher._wait_for_helper_startup(
        config,
        context,
        process,
        control_anchor_fd=91,
        ready_timeout_seconds=0.0,
    )

    assert result.message == "Nexus UI Web helper state could not be persisted: disk full"
    assert events == ["tree", "terminate", "anchor"]


def test_windows_job_retains_handle_when_checked_close_fails(monkeypatch: MonkeyPatch) -> None:
    job = WindowsKillOnCloseJob(handle=91)

    def fail_close(handle: int) -> None:
        assert handle == 91
        raise OSError("close failed")

    closed: list[int] = []
    monkeypatch.setattr(windows_lifecycle, "_close_windows_job_handle", fail_close)

    with pytest.raises(OSError, match="close failed"):
        job.close_checked()

    assert job.handle == 91

    monkeypatch.setattr(windows_lifecycle, "_close_windows_job_handle", closed.append)
    job.close_checked()

    assert closed == [91]
    assert job.handle == 0


def test_windows_job_regular_close_keeps_best_effort_lifecycle_semantics(monkeypatch: MonkeyPatch) -> None:
    job = WindowsKillOnCloseJob(handle=91)
    closed: list[int] = []
    monkeypatch.setattr(windows_lifecycle, "close_windows_handle", closed.append)

    job.close()

    assert closed == [91]
    assert job.handle == 0
