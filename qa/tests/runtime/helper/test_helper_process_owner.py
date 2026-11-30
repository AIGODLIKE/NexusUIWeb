from __future__ import annotations

import subprocess
from pathlib import Path
from typing import cast

from pytest import MonkeyPatch

from nexus_web.cef import launcher
from nexus_web.cef.args import HelperLaunchConfig
from nexus_web.contracts.availability import (
    WebHelperStatus,
)
from nexus_web.identity.paths import WebDataScope
from nexus_web.runtime.helper.lifecycle_policy import HelperLifecyclePolicy
from nexus_web.runtime.helper.process_owner import HelperProcessHandles, HelperProcessOwner
from nexus_web.runtime.helper.state import HelperProcessState
from nexus_web.runtime.helper.upstream import (
    HostUpstreamChannel,
)
from qa.tests.runtime.helper._helper_component_fixtures import (
    _AliveProcess,
    _ClosableUpstream,
    _ExitedProcess,
    _helper_timing_events,
    _redirect_helper_runtime_roots,
    _runtime_package,
    _StartedProcess,
)


def test_process_owner_start_new_process_builds_config_and_records_success(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    _redirect_helper_runtime_roots(monkeypatch, tmp_path)
    state = HelperProcessState(runtime_id="runtime.main")
    captured_configs: list[HelperLaunchConfig] = []
    reset_calls: list[None] = []
    clock_values = iter((100.0, 104.0))

    def clock() -> float:
        return next(clock_values)

    def launch(config: HelperLaunchConfig, *, ready_timeout_seconds: float) -> launcher.HelperLaunchResult:
        captured_configs.append(config)
        assert ready_timeout_seconds == 0.25
        return launcher.HelperLaunchResult(
            process=cast("subprocess.Popen[bytes]", _StartedProcess(4321)),
            command=(),
            working_dir=str(config.package_path),
            message="helper running",
        )

    def terminate(process: subprocess.Popen[bytes], *, shutdown_timeout_seconds: float) -> int | None:
        del process
        assert shutdown_timeout_seconds == 2.0
        return 0

    owner = HelperProcessOwner(
        state=state,
        policy=HelperLifecyclePolicy(ready_timeout_seconds=0.25),
        launcher=launch,
        terminator=terminate,
        clock=clock,
    )
    scope = WebDataScope(
        runtime_id="runtime.main",
        helper_key="helper.main",
        browser_state_key="browser.main",
        process_token="process.token",
    )

    try:
        info = owner.start_new_process(
            _runtime_package(),
            data_scope=scope,
            reset_readback=lambda: reset_calls.append(None),
        )

        assert info.status == WebHelperStatus.RUNNING
        assert info.pid == 4321
        assert info.message == "helper running"
        assert reset_calls == [None]
        assert len(captured_configs) == 1
        config = captured_configs[0]
        assert state.launch_config is config
        assert config.executable == Path("/tmp/nexus-package/helper/NexusWebHelper")
        assert config.package_path == Path("/tmp/nexus-package")
        assert config.helper_key == "helper.main"
        assert config.process_token == "process.token"
        assert config.helper_protocol == 2
        assert not config.requires_control_ack
        assert config.helper_paths == state.helper_paths
        assert config.browser_state_paths == state.browser_state_paths
        assert state.started_at_monotonic == 104.0
        events = _helper_timing_events(state)
        assert [event["event"] for event in events] == ["helper_warmup_begin", "helper_warmup_end"]
        assert events[1]["detail"] == {"pid": 4321, "status": "running"}
    finally:
        owner.stop(quit_request=lambda config: "quit")


def test_process_owner_start_new_process_records_launcher_failure(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    _redirect_helper_runtime_roots(monkeypatch, tmp_path)
    state = HelperProcessState(runtime_id="runtime.main")

    def launch(config: HelperLaunchConfig, *, ready_timeout_seconds: float) -> launcher.HelperLaunchResult:
        del config, ready_timeout_seconds
        return launcher.HelperLaunchResult(
            process=None,
            command=(),
            working_dir="/tmp/nexus-package",
            message="helper failed",
            exit_code=7,
        )

    owner = HelperProcessOwner(state=state, policy=HelperLifecyclePolicy(), launcher=launch)

    info = owner.start_new_process(
        _runtime_package(),
        data_scope=WebDataScope(runtime_id="runtime.main"),
        reset_readback=lambda: None,
    )

    assert info.status == WebHelperStatus.START_FAILED
    assert info.last_exit_code == 7
    assert info.message == "helper failed"
    assert state.process is None
    assert state.launch_config is None
    events = _helper_timing_events(state)
    assert [event["event"] for event in events] == ["helper_warmup_begin", "helper_warmup_end"]
    assert events[1]["detail"] == {"exit_code": 7, "message": "helper failed", "status": "start_failed"}


def test_process_owner_start_new_process_rejects_missing_launch_paths() -> None:
    state = HelperProcessState(runtime_id="runtime.main")
    launch_calls: list[None] = []
    reset_calls: list[None] = []

    def launch(config: HelperLaunchConfig, *, ready_timeout_seconds: float) -> launcher.HelperLaunchResult:
        del config, ready_timeout_seconds
        launch_calls.append(None)
        raise AssertionError("launcher must not run when launch paths are incomplete")

    owner = HelperProcessOwner(state=state, policy=HelperLifecyclePolicy(), launcher=launch)

    info = owner.start_new_process(
        _runtime_package(data_root=None),
        data_scope=None,
        reset_readback=lambda: reset_calls.append(None),
    )

    assert info.status == WebHelperStatus.START_FAILED
    assert info.message == "Nexus UI Web helper package is missing launch paths."
    assert launch_calls == []
    assert reset_calls == []
    assert state.helper_paths is None


def test_process_owner_reports_upstream_channel_initialization_failure(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    _redirect_helper_runtime_roots(monkeypatch, tmp_path)
    state = HelperProcessState(runtime_id="runtime.main")

    def fail_upstream_channel() -> HostUpstreamChannel:
        raise OSError("native upstream reader symbol is missing")

    monkeypatch.setattr(
        "nexus_web.runtime.helper.process_owner.create_host_upstream_channel",
        fail_upstream_channel,
    )
    owner = HelperProcessOwner(state=state, policy=HelperLifecyclePolicy())

    info = owner.start_new_process(
        _runtime_package(),
        data_scope=WebDataScope(runtime_id="runtime.main"),
        reset_readback=lambda: None,
    )

    assert info.status == WebHelperStatus.START_FAILED
    assert info.message == (
        "Web runtime upstream channel could not be initialized: native upstream reader symbol is missing"
    )
    assert state.helper_paths is None
    assert state.upstream_channel is None


def test_process_owner_records_warmup_end_when_secure_channel_fails(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    _redirect_helper_runtime_roots(monkeypatch, tmp_path)
    state = HelperProcessState(runtime_id="runtime.main")

    def open_host_watchdog_noop(self: HelperProcessHandles) -> int | None:
        del self
        return None

    def fail_secret_channel(self: HelperProcessOwner, watchdog_read_fd: int | None) -> None:
        del watchdog_read_fd
        self._state.status = WebHelperStatus.START_FAILED
        self._state.message = "Nexus UI Web helper secure key channel could not be created."
        return None

    def launch(config: HelperLaunchConfig, *, ready_timeout_seconds: float) -> launcher.HelperLaunchResult:
        del config, ready_timeout_seconds
        raise AssertionError("launcher must not run without a secure channel")

    monkeypatch.setattr(HelperProcessHandles, "open_host_watchdog", open_host_watchdog_noop)
    monkeypatch.setattr(HelperProcessOwner, "_create_windows_secret_channel", fail_secret_channel)
    owner = HelperProcessOwner(state=state, policy=HelperLifecyclePolicy(), launcher=launch)

    info = owner.start_new_process(
        _runtime_package(platform="windows"),
        data_scope=WebDataScope(runtime_id="runtime.main"),
        reset_readback=lambda: None,
    )

    assert info.status == WebHelperStatus.START_FAILED
    assert info.message == "Nexus UI Web helper secure key channel could not be created."
    assert state.upstream_channel is None
    events = _helper_timing_events(state)
    assert [event["event"] for event in events] == ["helper_warmup_begin", "helper_warmup_end"]
    assert events[1]["detail"] == {
        "message": "Nexus UI Web helper secure key channel could not be created.",
        "status": "start_failed",
    }


def test_process_owner_stop_without_process_closes_stranded_upstream_channel() -> None:
    state = HelperProcessState(runtime_id="runtime.main")
    upstream = _ClosableUpstream()
    state.upstream_channel = cast(HostUpstreamChannel, upstream)
    owner = HelperProcessOwner(state=state, policy=HelperLifecyclePolicy())

    info = owner.stop(quit_request=lambda config: "quit")

    assert upstream.closed
    assert state.upstream_channel is None
    assert info.status == WebHelperStatus.STOPPED


def test_helper_restart_count_resets_after_stable_running_period() -> None:
    now = 1000.0

    def clock() -> float:
        return now

    policy = HelperLifecyclePolicy(restart_count_reset_after_seconds=60.0)
    state = HelperProcessState(runtime_id="runtime.main")
    owner = HelperProcessOwner(state=state, policy=policy, clock=clock)
    state.process = cast("subprocess.Popen[bytes]", _AliveProcess())
    state.started_at_monotonic = now
    state.restart_count = 2

    # Still inside the stabilization window: the budget is NOT refilled, so a
    # genuine boot loop that keeps crashing still trips RESTART_LIMITED.
    now = 1000.0 + 30.0
    assert owner.poll_process() is False
    assert state.restart_count == 2

    # Stable past the window: the prior crashes are treated as absorbed and the
    # budget is refilled, so two crashes spread across a long healthy session no
    # longer permanently latch the helper.
    now = 1000.0 + 60.0
    assert owner.poll_process() is False
    assert state.status == WebHelperStatus.RUNNING
    assert state.restart_count == 0


def test_helper_restart_count_resets_when_exit_follows_stable_run() -> None:
    now = 1000.0

    def clock() -> float:
        return now

    policy = HelperLifecyclePolicy(restart_count_reset_after_seconds=60.0)
    state = HelperProcessState(runtime_id="runtime.main")
    owner = HelperProcessOwner(state=state, policy=policy, clock=clock)
    state.process = cast("subprocess.Popen[bytes]", _ExitedProcess(1))
    state.started_at_monotonic = now
    state.restart_count = 2

    # A crash after a long healthy run is a fresh burst even though nothing polled
    # the helper while it was up -- the budget is refilled on the exit/crash path.
    now = 1000.0 + 70.0
    assert owner.poll_process() is True
    assert state.status == WebHelperStatus.CRASHED
    assert state.restart_count == 0


def test_helper_restart_count_kept_when_crash_follows_short_run() -> None:
    now = 1000.0

    def clock() -> float:
        return now

    policy = HelperLifecyclePolicy(restart_count_reset_after_seconds=60.0)
    state = HelperProcessState(runtime_id="runtime.main")
    owner = HelperProcessOwner(state=state, policy=policy, clock=clock)
    state.process = cast("subprocess.Popen[bytes]", _ExitedProcess(1))
    state.started_at_monotonic = now
    state.restart_count = 1

    # A crash within the stabilization window is still part of a recent burst, so
    # the budget is preserved and a repeat will trip RESTART_LIMITED.
    now = 1000.0 + 10.0
    assert owner.poll_process() is True
    assert state.status == WebHelperStatus.CRASHED
    assert state.restart_count == 1
