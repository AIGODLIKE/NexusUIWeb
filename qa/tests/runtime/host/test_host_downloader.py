from __future__ import annotations

import shutil
import time
from collections.abc import Iterable
from pathlib import Path
from typing import cast

import pytest

from nexus_web.host.draw_loop import WebHostDrawLoopState, get_web_host_draw_loop_state, register_web_host_draw_loop
from nexus_web.host.draw_loop import scheduler as host_pump_scheduler
from nexus_web.host.draw_loop.runtime import web_host_pump_timer_tick
from nexus_web.host.lifecycle import activation
from nexus_web.host.lifecycle.runtime import (
    WebHostLifecycleHookState,
    _unregister_loop_if_idle,
    install_web_host_lifecycle_hooks,
)
from nexus_web.host.window.registry import WebHostAreaKey, WebWindowRegistry
from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from nexus_web.runtime_downloader import model
from nexus_web.runtime_downloader.controller import (
    DownloaderController,
    DownloaderPumpResult,
    DownloaderTrigger,
)
from nexus_web.runtime_downloader.job_manager import DownloaderJobManager
from nexus_web.runtime_downloader.job_runtime import PanelEventResult
from nexus_web.runtime_downloader.panel import build_panel_model
from qa.tests.runtime._runtime_fixtures import (
    _controller,
    _FakeHandle,
    _FakeServices,
    _RecordingLauncher,
)
from qa.tests.runtime.host._host_fakes import _FakeLoopBackend, _FakeLoopRuntime


@pytest.fixture(autouse=True)
def isolated_runtime_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("NEXUS_WEB_UI_HOME", str(tmp_path / "home"))


class _FakeBlenderEvent:
    def __init__(self, *, type: str, value: str) -> None:
        self.type = type
        self.value = value
        self.mouse_x = 101.0
        self.mouse_y = 202.0
        self.shift = False
        self.ctrl = False
        self.alt = False
        self.oskey = False
        self.unicode = ""


class _FakeDownloaderPort:
    def __init__(self) -> None:
        self.notify_calls = 0
        self.runtime_required_calls = 0
        self.notify_result = True
        self.notify_error: RuntimeError | None = None
        self.pump_calls = 0
        self.keep_timer = True
        self.interval_seconds = 0.5
        self.active_work = True
        self.active_work_error: RuntimeError | None = None
        self.stop_calls = 0
        self.stop_error: RuntimeError | None = None
        self.panel_error: RuntimeError | None = None
        self.local_install_error: RuntimeError | None = None
        self.recovery_prepared = False

    def pump(self) -> DownloaderPumpResult:
        self.pump_calls += 1
        return DownloaderPumpResult(keep_timer=self.keep_timer, interval_seconds=self.interval_seconds)

    def notify_client_bound(self) -> bool:
        self.notify_calls += 1
        if self.notify_error is not None:
            raise self.notify_error
        return self.notify_result

    def notify_runtime_package_required(self) -> bool:
        self.runtime_required_calls += 1
        if self.notify_error is not None:
            raise self.notify_error
        return self.notify_result

    def has_active_work(self) -> bool:
        if self.active_work_error is not None:
            raise self.active_work_error
        return self.active_work

    def resume_after_file_load(self) -> bool:
        return self.notify_runtime_package_required() or self.has_active_work()

    def prepare_recovery(self) -> None:
        self.recovery_prepared = True

    def stop_for_host_deactivation(self) -> None:
        self.stop_calls += 1
        if self.stop_error is not None:
            raise self.stop_error

    def panel_state(self) -> None:
        return None

    def panel_event(self, *, window_pointer: int, area_pointer: int, x: float, y: float, kind: str) -> PanelEventResult:
        del window_pointer, area_pointer, x, y, kind
        if self.panel_error is not None:
            raise self.panel_error
        return PanelEventResult(consumed=False)

    def request_local_install(self, zip_path: Path) -> None:
        del zip_path
        if self.local_install_error is not None:
            raise self.local_install_error
        return None


def _pumping_port(port: _FakeDownloaderPort) -> _FakeDownloaderPort:
    return port


def test_bound_client_notification_registers_downloader_loop() -> None:
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend()
    port = _pumping_port(_FakeDownloaderPort())
    state.downloader = port

    activation.notify_web_host_downloader_client_bound()

    assert port.notify_calls == 1
    assert state.draw_handlers
    assert state.timer_registered is True


def test_bound_client_notification_without_work_keeps_loop_unregistered() -> None:
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend()
    port = _pumping_port(_FakeDownloaderPort())
    port.notify_result = False
    state.downloader = port

    activation.notify_web_host_downloader_client_bound()

    assert port.notify_calls == 1
    assert not state.draw_handlers


def test_bound_client_notification_reports_controller_failure() -> None:
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend()
    port = _pumping_port(_FakeDownloaderPort())
    port.notify_error = RuntimeError("notify exploded")
    state.downloader = port

    with pytest.raises(RuntimeError, match="notify exploded"):
        activation.notify_web_host_downloader_client_bound()


def test_runtime_package_requirement_registers_downloader_loop() -> None:
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend()
    port = _pumping_port(_FakeDownloaderPort())
    state.downloader = port

    activation.notify_web_host_downloader_runtime_package_required()

    assert port.runtime_required_calls == 1
    assert state.draw_handlers
    assert state.timer_registered is True


def test_notify_client_bound_filters_bindings_and_runtime_blockers(tmp_path: Path) -> None:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    services.panel_trigger = DownloaderTrigger(window_pointer=10, area_pointer=20)

    assert controller.notify_client_bound() is True
    view = controller.panel_state()
    assert view is not None
    assert (view.window_pointer, view.area_pointer) == (10, 20)

    clean_controller = _controller(tmp_path / "clean", _RecordingLauncher(), services)
    services.blocker_codes = ("native_bridge_missing",)
    assert clean_controller.notify_client_bound() is False
    assert clean_controller.panel_state() is None

    services.active_bindings = False
    assert clean_controller.notify_client_bound() is False


def test_later_runtime_requirement_reopens_a_closed_prompt(tmp_path: Path) -> None:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)

    assert controller.notify_client_bound() is True
    view = controller.panel_state()
    assert view is not None
    frame = services.frame
    assert frame is not None

    model = build_panel_model(
        view,
        scale=frame.scale,
        chinese=False,
        measure=services.measure_panel_text,
    )
    close_x, close_y, close_w, close_h = model.close_rect
    x = close_x + close_w / 2
    y = close_y + close_h / 2
    controller.panel_event(window_pointer=123, area_pointer=456, x=x, y=y, kind="press")
    controller.panel_event(window_pointer=123, area_pointer=456, x=x, y=y, kind="release")
    hidden = controller.panel_state()
    assert hidden is not None and hidden.visible is False

    assert controller.notify_runtime_package_required() is True
    reopened = controller.panel_state()
    assert reopened is not None and reopened.visible is True


def test_later_runtime_requirement_ignores_non_package_blockers(tmp_path: Path) -> None:
    services = _FakeServices()
    services.blocker_codes = ("native_bridge_missing",)
    controller = _controller(tmp_path, _RecordingLauncher(), services)

    assert controller.notify_runtime_package_required() is False
    assert controller.panel_state() is None


def test_bound_prompt_waits_for_area_and_relocates_when_area_disappears(tmp_path: Path) -> None:
    services = _FakeServices()
    services.panel_trigger = None
    controller = _controller(tmp_path, _RecordingLauncher(), services)

    assert controller.notify_client_bound() is True
    assert controller.panel_state() is None
    assert controller.has_active_work() is True

    services.panel_trigger = DownloaderTrigger(10, 20)
    services.valid_panel_areas = {(10, 20)}
    controller.pump()
    first = controller.panel_state()
    assert first is not None
    assert (first.window_pointer, first.area_pointer) == (10, 20)

    services.panel_trigger = DownloaderTrigger(30, 40)
    services.valid_panel_areas = {(30, 40)}
    controller.pump()
    relocated = controller.panel_state()
    assert relocated is not None
    assert (relocated.window_pointer, relocated.area_pointer) == (30, 40)


def test_bound_prompt_waits_until_panel_event_operator_is_ready(tmp_path: Path) -> None:
    services = _FakeServices()
    services.panel_trigger = DownloaderTrigger(10, 20)
    services.panel_interaction_ready = False
    controller = _controller(tmp_path, _RecordingLauncher(), services)

    assert controller.notify_client_bound() is True
    assert controller.panel_state() is None
    assert controller.has_active_work() is True
    assert services.panel_interaction_windows == [10]

    services.panel_interaction_ready = True
    controller.pump()

    view = controller.panel_state()
    assert view is not None
    assert (view.window_pointer, view.area_pointer) == (10, 20)
    assert services.panel_interaction_windows == [10, 10]


def test_request_download_online_gate_and_manifest_gate(tmp_path: Path) -> None:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    services.panel_trigger = DownloaderTrigger(window_pointer=10, area_pointer=20)
    controller.notify_client_bound()

    services.online_allowed = False
    assert controller.request_download() is model.ErrorCode.OFFLINE
    assert controller.prompt_error is not None
    assert controller.prompt_offline_override is False

    services.online_override = True
    assert controller.request_download() is model.ErrorCode.OFFLINE
    assert controller.prompt_offline_override is True

    services.online_allowed = True
    services.manifest = None
    assert controller.request_download() is model.ErrorCode.NO_PACKAGE

    services.manifest = "https://example.test/manifest.json"
    assert controller.request_download() is None
    assert controller.active_job_id is not None

    services.panel_trigger = DownloaderTrigger(window_pointer=30, area_pointer=40)
    assert controller.notify_client_bound() is True
    active_view = controller.panel_state()
    assert active_view is not None
    assert (active_view.window_pointer, active_view.area_pointer) == (10, 20)
    assert controller.has_active_work() is True


def test_first_pump_recovers_disk_job_and_reports_scan_failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    paused_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._jobs.discard(paused_id)
    leftover = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")

    controller2 = _controller(tmp_path, _RecordingLauncher(), services)
    controller2.prepare_recovery()
    result = controller2.pump()
    assert controller2.active_job_id == leftover
    assert result.keep_timer is True

    controller3 = _controller(tmp_path, _RecordingLauncher(), services)
    controller3.prepare_recovery()

    def explode(self: object) -> None:
        raise RuntimeError("scan exploded")

    monkeypatch.setattr(DownloaderJobManager, "scan", explode)
    result = controller3.pump()
    assert services.reported_errors
    assert result == DownloaderPumpResult(keep_timer=False, interval_seconds=0.5)


def test_recovery_adopts_job_after_observed_worker_lock_releases(tmp_path: Path) -> None:
    services = _FakeServices()
    services.panel_trigger = DownloaderTrigger(10, 20)
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    worker_lock = SystemFileLock(model.job_paths_for(tmp_path / "jobs", job_id).worker_lock_path)
    worker_lock.acquire()
    try:
        recovered = _controller(tmp_path, _RecordingLauncher(), services)
        recovered.prepare_recovery()
        assert recovered.notify_client_bound() is True
        assert recovered.panel_state() is None
        first = recovered.pump()
        assert recovered.active_job_id is None
        assert recovered.panel_state() is None
        assert first.keep_timer is True
    finally:
        worker_lock.release()

    second = recovered.pump()
    assert recovered.active_job_id == job_id
    assert second.keep_timer is True


def test_recovery_stops_polling_after_corrupt_worker_lock_releases(tmp_path: Path) -> None:
    corrupt_id = "00000000000000ff"
    paths = model.job_paths_for(tmp_path / "jobs", corrupt_id)
    paths.job_dir.mkdir(parents=True)
    paths.request_path.write_text("{broken\n", encoding="utf-8")
    worker_lock = SystemFileLock(paths.worker_lock_path)
    worker_lock.acquire()
    try:
        controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
        controller.prepare_recovery()
        assert controller.pump().keep_timer is True
    finally:
        worker_lock.release()

    assert controller.pump().keep_timer is False
    assert controller.has_active_work() is False


def test_worker_exit_wait_uses_monotonic_timeout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ticks = iter((0.0, 0.0, 0.5, 1.0))
    controller = _controller(
        tmp_path,
        _RecordingLauncher(),
        _FakeServices(),
        monotonic=lambda: next(ticks),
    )
    job_id = model.generate_job_id()

    def always_alive(_job_id: str) -> bool:
        return True

    def no_sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(controller._jobs, "is_worker_alive", always_alive)
    monkeypatch.setattr("nexus_web.runtime_downloader.job_manager.time.sleep", no_sleep)

    assert controller._jobs.wait_for_exit(job_id, timeout_seconds=1.0) is False


def test_recovery_does_not_recreate_job_removed_by_other_host(tmp_path: Path) -> None:
    controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    worker_lock = SystemFileLock(paths.worker_lock_path)
    worker_lock.acquire()
    try:
        recovered = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
        recovered.prepare_recovery()
        assert recovered.pump().keep_timer is True
    finally:
        worker_lock.release()
    shutil.rmtree(paths.job_dir)

    assert recovered.pump().keep_timer is False
    assert not paths.job_dir.exists()


def _host_with_downloader(controller: DownloaderController) -> tuple[_FakeLoopBackend, WebHostDrawLoopState]:
    backend = _FakeLoopBackend()
    runtime = _FakeLoopRuntime(())
    registry = WebWindowRegistry()
    loop = register_web_host_draw_loop(backend=backend, runtime=runtime, registry=registry)
    loop.downloader = controller
    install_web_host_lifecycle_hooks(
        backend=backend, runtime=runtime, registry=registry, state=WebHostLifecycleHookState()
    )
    return backend, loop


@pytest.mark.parametrize("post_handler", ("load_post", "load_post_fail"))
def test_file_load_resumes_update_through_service_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, post_handler: str
) -> None:
    from nexus_web.cef import process_control
    from nexus_web.runtime.availability.package import public_runtime
    from qa.tests.runtime._runtime_fixtures import _isolated_public_runtime_layout

    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    package_id = "nexus-web-ui-runtime-macos-arm64-current"
    layout.package_root(package_id).mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)
    executable = str(layout.package_root(package_id) / "Contents/MacOS/NexusWebUIRuntime")
    Path(executable).parent.mkdir(parents=True)
    Path(executable).touch()

    def kernel_path(_pid: int) -> str:
        return executable

    monkeypatch.setattr(process_control, "macos_process_executable", kernel_path)
    services = _FakeServices()
    services.helper_executable = executable
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services)
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._adopt_job(job_id)
    paths = model.job_paths_for(tmp_path / "jobs", job_id)

    model.write_job_state(
        paths.state_path,
        model.JobState(
            sequence=1,
            status=model.TaskStatus.WAITING,
            stage=model.WorkStage.START,
            source=model.JobSource.ONLINE,
            artifact_id="a",
            artifact_url="https://example.test/x.zip",
            local_zip_path=None,
            downloaded_bytes=1,
            total_bytes=1,
            speed_bytes_per_second=0.0,
            prepared_dir=str(tmp_path / "staging"),
            commit_started=True,
            error_code=None,
            error_message=None,
        ),
        durable=True,
    )
    services.runtime_available = True
    services.blocker_codes = ()
    backend, loop = _host_with_downloader(controller)
    backend.app_handlers["load_pre"][0]()
    assert not loop.timer_registered
    backend.app_handlers[post_handler][0]()
    assert len(backend.timer_callbacks) == 1
    assert backend.timer_callbacks[0]() is None
    assert services.invalidated == 1
    assert services.started_helper == 1
    assert controller.active_job_id is None
    assert not loop.timer_registered


def test_file_load_reconciles_hidden_job_after_worker_exit(tmp_path: Path) -> None:
    services = _FakeServices()
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services)
    controller.notify_client_bound()
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._adopt_job(job_id)
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    model.write_job_state(
        paths.state_path,
        model.JobState(
            sequence=1,
            status=model.TaskStatus.WAITING,
            stage=model.WorkStage.NONE,
            source=model.JobSource.ONLINE,
            artifact_id="a",
            artifact_url="https://example.test/x.zip",
            local_zip_path=None,
            downloaded_bytes=1,
            total_bytes=1,
            speed_bytes_per_second=0.0,
            prepared_dir=str(tmp_path / "staging"),
            commit_started=False,
            error_code=None,
            error_message=None,
        ),
        durable=True,
    )
    controller._jobs.start(job_id)
    controller.pump()
    assert model.read_job_control(paths.control_path).command is model.ControlCommand.INSTALL_ALLOWED
    assert services.stopped_broker == 1
    view = controller.panel_state()
    assert view is not None
    panel = build_panel_model(view, scale=1.0, chinese=False, measure=services.measure_panel_text)
    x, y, width, height = panel.close_rect
    for kind in ("press", "release"):
        controller.panel_event(
            window_pointer=view.window_pointer,
            area_pointer=view.area_pointer,
            x=x + width / 2,
            y=y + height / 2,
            kind=kind,
        )
    backend, loop = _host_with_downloader(controller)
    backend.app_handlers["load_pre"][0]()
    launcher.handle.exit_code = 1
    services.blocker_codes = ()
    services.runtime_available = True
    assert not controller.has_active_work()
    backend.app_handlers["load_post"][0]()
    assert loop.timer_callback is not None
    assert loop.timer_callback() is None
    assert services.activated_broker == 1
    assert not loop.timer_registered


def test_file_load_drops_panel_press_from_previous_project(tmp_path: Path) -> None:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    controller.notify_client_bound()
    assert controller.request_download() is None
    view = controller.panel_state()
    assert view is not None
    panel = build_panel_model(view, scale=1.0, chinese=False, measure=services.measure_panel_text)
    x, y, width, height = panel.close_rect
    x += width / 2
    y += height / 2
    controller.panel_event(window_pointer=123, area_pointer=456, x=x, y=y, kind="press")
    backend, loop = _host_with_downloader(controller)
    backend.app_handlers["load_pre"][0]()
    services.blocker_codes = ()
    services.panel_trigger = DownloaderTrigger(321, 654)
    services.valid_panel_areas = {(321, 654)}
    backend.app_handlers["load_post"][0]()
    assert loop.timer_callback is not None and loop.timer_callback() is not None
    controller.panel_event(window_pointer=321, area_pointer=654, x=x, y=y, kind="release")
    view = controller.panel_state()
    assert view is not None and view.window_pointer == 321 and view.visible


def test_stop_for_host_deactivation_ladder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    services = _FakeServices()
    launcher = _RecordingLauncher()
    clock_value = 0.0

    def jumping_clock() -> float:
        nonlocal clock_value
        clock_value += 3.0
        return clock_value

    controller = _controller(tmp_path, launcher, services, monotonic=jumping_clock)
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._adopt_job(job_id)
    paths = model.job_paths_for(tmp_path / "jobs", job_id)

    def write_state(status: model.TaskStatus, stage: model.WorkStage, *, commit: bool = False) -> None:
        model.write_job_state(
            paths.state_path,
            model.JobState(
                sequence=1,
                status=status,
                stage=stage,
                source=model.JobSource.ONLINE,
                artifact_id="a",
                artifact_url="https://example.test/x.zip",
                local_zip_path=None,
                downloaded_bytes=1,
                total_bytes=100,
                speed_bytes_per_second=0.0,
                prepared_dir=None,
                commit_started=commit,
                error_code=None,
                error_message=None,
            ),
            durable=True,
        )

    handle = _FakeHandle(exit_code=None)
    launcher.handle = handle
    controller._jobs.start(job_id)
    write_state(model.TaskStatus.RUNNING, model.WorkStage.DOWNLOAD)
    controller.stop_for_host_deactivation()
    assert model.read_job_control(paths.control_path).command is model.ControlCommand.PAUSE

    handle2 = _FakeHandle(exit_code=None)
    launcher.handle = handle2
    controller._jobs.start(job_id)
    write_state(model.TaskStatus.RUNNING, model.WorkStage.FETCH)
    controller.stop_for_host_deactivation()
    assert model.read_job_control(paths.control_path).command is model.ControlCommand.STOP_BEFORE_INSTALL

    handle3 = _FakeHandle(exit_code=None)
    launcher.handle = handle3
    controller._jobs.start(job_id)
    write_state(model.TaskStatus.RUNNING, model.WorkStage.INSTALL, commit=True)
    started = time.monotonic()
    controller.stop_for_host_deactivation()
    assert time.monotonic() - started < 3.0
    assert handle3.killed is False
    handle3.exit_code = 0

    handle4 = _FakeHandle(exit_code=None)
    launcher.handle = handle4
    controller._jobs.start(job_id)
    write_state(model.TaskStatus.RUNNING, model.WorkStage.INSTALL)

    def always_force_stopped(job: str) -> bool:
        return True

    monkeypatch.setattr(controller._jobs, "force_stop", always_force_stopped)
    controller.stop_for_host_deactivation()
    assert model.read_job_control(paths.control_path).command is model.ControlCommand.STOP_BEFORE_INSTALL


def test_install_and_stop_downloader_activity(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    state = get_web_host_draw_loop_state()
    port = _pumping_port(_FakeDownloaderPort())
    monkeypatch.setattr(
        "nexus_web.host.runtime_downloader.new_runtime_downloader_controller",
        lambda: port,
    )

    activation.install_web_host_downloader_activity()
    assert state.downloader is port

    with pytest.raises(RuntimeError, match="already installed"):
        activation.install_web_host_downloader_activity()

    activation.stop_web_host_downloader_activity()
    assert state.downloader is None
    assert port.stop_calls == 1


def test_downloader_stop_uninstalls_picker_without_controller(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(
        "nexus_web.backend.runtime_downloader.picker.uninstall_runtime_zip_picker",
        lambda: calls.append(True),
    )

    activation.stop_web_host_downloader_activity()

    assert calls == [True]


def test_downloader_stop_attempts_controller_after_picker_cleanup_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = get_web_host_draw_loop_state()
    port = _pumping_port(_FakeDownloaderPort())
    state.downloader = port

    def fail_picker_cleanup() -> None:
        raise RuntimeError("picker cleanup failed")

    monkeypatch.setattr(
        "nexus_web.backend.runtime_downloader.picker.uninstall_runtime_zip_picker",
        fail_picker_cleanup,
    )

    with pytest.raises(RuntimeError, match="picker cleanup failed"):
        activation.stop_web_host_downloader_activity()

    assert port.stop_calls == 1
    assert state.downloader is None


def test_downloader_stop_failure_keeps_controller_for_retry() -> None:
    state = get_web_host_draw_loop_state()
    port = _pumping_port(_FakeDownloaderPort())
    port.stop_error = RuntimeError("stop failed")
    state.downloader = port

    with pytest.raises(RuntimeError, match="stop failed"):
        activation.stop_web_host_downloader_activity()
    assert state.downloader is port
    assert port.stop_calls == 1

    port.stop_error = None
    activation.stop_web_host_downloader_activity()
    assert state.downloader is None
    assert port.stop_calls == 2


def test_activation_downloader_failure_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    def record(name: str) -> None:
        calls.append(name)

    def install_event_token() -> object:
        return object()

    def new_session_port() -> object:
        return object()

    def install_session_port(port: object) -> object:
        return port

    def install_warmup(*, owner_id: str | None = None) -> None:
        del owner_id

    monkeypatch.setattr(
        activation, "install_web_host_lifecycle_hooks", lambda: record("install_web_host_lifecycle_hooks")
    )
    monkeypatch.setattr(
        activation,
        "install_web_host_builtin_state_providers",
        lambda: record("install_web_host_builtin_state_providers"),
    )
    monkeypatch.setattr(activation, "install_web_host_event_bridge", install_event_token)
    monkeypatch.setattr(activation, "new_web_session_host_port", new_session_port)
    monkeypatch.setattr(activation, "install_web_session_host_port", install_session_port)
    monkeypatch.setattr(activation, "install_web_host_runtime_warmup", install_warmup)

    def fail_downloader() -> None:
        raise RuntimeError("downloader install failed")

    monkeypatch.setattr(activation, "install_web_host_downloader_activity", fail_downloader)

    def cleanup(name: str) -> None:
        calls.append(name)

    monkeypatch.setattr(activation, "uninstall_web_host_runtime_warmup", lambda: cleanup("cleanup.warmup"))

    def stop_event(token: object) -> None:
        cleanup("cleanup.event_stop")

    def uninstall_session_port(port: object) -> None:
        cleanup("cleanup.session_port")

    def uninstall_event(token: object) -> None:
        cleanup("cleanup.event")

    monkeypatch.setattr(activation, "stop_web_host_event_bridge", stop_event)
    monkeypatch.setattr(activation, "uninstall_web_session_host_port", uninstall_session_port)
    monkeypatch.setattr(activation, "uninstall_web_host_event_bridge", uninstall_event)
    monkeypatch.setattr(activation, "uninstall_web_host_builtin_state_providers", lambda: cleanup("cleanup.builtin"))
    monkeypatch.setattr(activation, "uninstall_web_host_lifecycle_hooks", lambda: cleanup("cleanup.lifecycle"))
    monkeypatch.setattr(activation, "get_web_host_event_bridge_residual_token", lambda: None)

    with pytest.raises(RuntimeError, match="downloader install failed"):
        activation.activate_web_host(owner_id="owner.test")

    assert "cleanup.warmup" in calls
    assert "cleanup.event_stop" in calls
    assert "cleanup.session_port" in calls
    assert "cleanup.event" in calls
    assert "cleanup.builtin" in calls
    assert "cleanup.lifecycle" in calls
    assert activation.get_web_host_activation_token() is None


def test_pump_timer_tick_keeps_loop_alive_for_downloader_work() -> None:
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend()
    state.timer_registered = True
    port = _pumping_port(_FakeDownloaderPort())
    port.keep_timer = True
    port.interval_seconds = 0.5
    state.downloader = port

    interval = web_host_pump_timer_tick(state)

    assert interval == 0.5
    assert port.pump_calls == 1
    assert state.timer_registered is True

    port.keep_timer = False
    state.draw_handlers = {"handle": object()}
    state.timer_callback = lambda: 0.5
    interval = web_host_pump_timer_tick(state)
    assert interval is None
    assert not state.draw_handlers


def test_pump_timer_uses_high_resolution_only_for_downloader_animation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        host_pump_scheduler._timer_resolution,
        "acquire_interactive_timer_resolution",
        lambda: True,
    )
    monkeypatch.setattr(
        host_pump_scheduler._timer_resolution,
        "release_interactive_timer_resolution",
        lambda: None,
    )
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend()
    state.timer_registered = True
    port = _pumping_port(_FakeDownloaderPort())
    port.keep_timer = True
    port.interval_seconds = 1.0 / 60.0
    state.downloader = port

    assert web_host_pump_timer_tick(state) == pytest.approx(1.0 / 60.0)
    assert state.high_resolution_timer_active is True

    port.interval_seconds = 0.1
    assert web_host_pump_timer_tick(state) == 0.1
    assert state.high_resolution_timer_active is False


def test_lifecycle_idle_check_keeps_loop_for_downloader_work() -> None:
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend()
    state.timer_registered = True
    state.timer_callback = lambda: 0.5
    port = _pumping_port(_FakeDownloaderPort())
    port.active_work = True
    state.downloader = port

    _unregister_loop_if_idle(WebWindowRegistry(), backend=state.backend, draw_loop_state=state)
    assert state.timer_registered is True

    port.active_work = False
    _unregister_loop_if_idle(WebWindowRegistry(), backend=state.backend, draw_loop_state=state)
    assert state.timer_registered is False


def _panel_controller_for_wiring(tmp_path: Path) -> tuple[DownloaderController, _FakeServices]:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    controller.notify_client_bound()
    return controller, services


def test_event_dispatch_consumes_panel_hits_and_passes_keyboard(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.host.draw_loop import get_web_host_draw_loop_state
    from nexus_web.host.input.events import dispatch as host_events
    from qa.tests.runtime.host._host_fakes import _FakeEventBackend

    controller, _services = _panel_controller_for_wiring(tmp_path)
    state = get_web_host_draw_loop_state()
    state.downloader = controller
    backend = _FakeEventBackend(event_area_key=WebHostAreaKey(window_pointer=123, area_pointer=456))
    from nexus_web.host.input.pointer.blender_events import WebHostEventAreaPoint

    def inside_point(context: object, event: object) -> WebHostEventAreaPoint:
        return WebHostEventAreaPoint(
            area_key=WebHostAreaKey(window_pointer=123, area_pointer=456),
            x=100.0,
            y=100.0,
        )

    monkeypatch.setattr(backend, "area_point_from_event", inside_point)

    move = host_events.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="MOUSEMOVE", value="NOTHING"),
        backend=backend,
    )
    assert move == {"RUNNING_MODAL"}

    keyboard = host_events.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="A", value="PRESS"),
        backend=backend,
    )
    assert keyboard != {"RUNNING_MODAL"}


def test_panel_dispatch_failure_consumes_original_mouse_event() -> None:
    from nexus_web.host.draw_loop.runtime import dispatch_downloader_panel_event
    from nexus_web.host.input.pointer.blender_events import WebHostEventAreaPoint

    state = get_web_host_draw_loop_state()
    port = _pumping_port(_FakeDownloaderPort())
    port.panel_error = RuntimeError("panel failed")
    state.downloader = port

    result = dispatch_downloader_panel_event(
        area_point=WebHostEventAreaPoint(
            area_key=WebHostAreaKey(window_pointer=123, area_pointer=456),
            x=100.0,
            y=100.0,
        ),
        event_type="LEFTMOUSE",
        event_value="PRESS",
    )

    assert result == {"RUNNING_MODAL"}


def test_event_dispatch_panel_click_opens_zip_picker_and_cancel_creates_no_job(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.host.draw_loop import get_web_host_draw_loop_state
    from nexus_web.host.input.events import dispatch as host_events
    from qa.tests.runtime.host._host_fakes import _FakeEventBackend

    controller, services = _panel_controller_for_wiring(tmp_path)
    state = get_web_host_draw_loop_state()
    state.downloader = controller
    backend = _FakeEventBackend(event_area_key=WebHostAreaKey(window_pointer=123, area_pointer=456))

    opened: list[object] = []

    def fake_picker(on_choice: object) -> bool:
        opened.append(on_choice)
        return True

    monkeypatch.setattr("nexus_web.backend.runtime_downloader.picker.open_runtime_zip_picker", fake_picker)

    frame = services.frame
    assert frame is not None

    view = controller.panel_state()
    assert view is not None
    model = build_panel_model(
        view,
        scale=frame.scale,
        chinese=False,
        measure=lambda text, size: services.measure_panel_text(text, size),
    )
    local = next(button for button in model.buttons if button.key == "local_action")
    from nexus_web.host.input.pointer.blender_events import WebHostEventAreaPoint

    click_point = WebHostEventAreaPoint(
        area_key=WebHostAreaKey(window_pointer=123, area_pointer=456),
        x=local.rect[0] + local.rect[2] / 2,
        y=local.rect[1] + local.rect[3] / 2,
    )

    def area_point_with_click(context: object, event: object) -> WebHostEventAreaPoint:
        return click_point

    monkeypatch.setattr(backend, "area_point_from_event", area_point_with_click)

    press = host_events.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="PRESS"),
        backend=backend,
    )
    assert press == {"RUNNING_MODAL"}
    release = host_events.dispatch_web_host_blender_event(
        object(),
        _FakeBlenderEvent(type="LEFTMOUSE", value="RELEASE"),
        backend=backend,
    )
    assert release == {"RUNNING_MODAL"}
    assert len(opened) == 1

    on_choice = opened[0]
    assert callable(on_choice)
    on_choice(None)
    assert controller.active_job_id is None
    zip_path = tmp_path / "runtime.zip"
    zip_path.write_bytes(b"zip")
    on_choice(zip_path)
    assert controller.active_job_id is not None


def test_zip_picker_callback_contains_late_local_install_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.backend.runtime_downloader import open_downloader_zip_picker

    controller, _services = _panel_controller_for_wiring(tmp_path)
    callbacks: list[object] = []

    def fake_picker(on_choice: object) -> bool:
        callbacks.append(on_choice)
        return True

    def fail_local_install(path: Path) -> None:
        del path
        raise RuntimeError("job became busy")

    monkeypatch.setattr("nexus_web.backend.runtime_downloader.picker.open_runtime_zip_picker", fake_picker)
    monkeypatch.setattr(controller, "request_local_install", fail_local_install)
    open_downloader_zip_picker(controller)

    callback = callbacks[0]
    assert callable(callback)
    callback(tmp_path / "runtime.zip")


def test_draw_handler_invokes_downloader_card_for_trigger_area(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.host.draw_loop import get_web_host_draw_loop_state
    from nexus_web.host.draw_loop.runtime import web_host_draw_handler

    controller, _services = _panel_controller_for_wiring(tmp_path)
    area_key = WebHostAreaKey(window_pointer=123, area_pointer=456)
    state = get_web_host_draw_loop_state()
    state.backend = _FakeLoopBackend(area_key=area_key)
    state.downloader = controller

    calls: list[tuple[object, object]] = []

    def fake_draw(*, area_key: object, downloader: object) -> None:
        calls.append((area_key, downloader))

    monkeypatch.setattr("nexus_web.backend.runtime_downloader.panel.draw_downloader_card", fake_draw)
    web_host_draw_handler(state)

    assert len(calls) == 1
    assert calls[0][1] is controller

    state.downloader = None
    web_host_draw_handler(state)
    assert len(calls) == 1


def test_pump_timer_tick_tags_panel_area_for_redraw(tmp_path: Path) -> None:
    from nexus_web.host.draw_loop.runtime import web_host_pump_timer_tick

    controller, _services = _panel_controller_for_wiring(tmp_path)
    area_key = WebHostAreaKey(window_pointer=123, area_pointer=456)
    state = get_web_host_draw_loop_state()
    backend = _FakeLoopBackend(area_key=area_key)
    state.backend = backend
    state.timer_registered = True
    state.downloader = controller

    interval = web_host_pump_timer_tick(state)

    assert interval is not None
    assert (area_key,) in backend.redraw_area_key_calls


def test_layer_and_event_operator_windows_include_panel_window(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.host.lifecycle.runtime import _reconcile_event_operator_records
    from nexus_web.host.window.layer_coordination import _active_web_window_pointers

    controller, _services = _panel_controller_for_wiring(tmp_path)
    state = get_web_host_draw_loop_state()
    state.downloader = controller

    assert 123 in _active_web_window_pointers()

    reconciled: list[set[int]] = []

    def fake_reconcile(pointers: object) -> bool:
        if isinstance(pointers, (set, frozenset)):
            converted: set[int] = set()
            for pointer in cast("set[object] | frozenset[object]", pointers):
                if isinstance(pointer, int):
                    converted.add(pointer)
            reconciled.append(converted)
        return True

    monkeypatch.setattr("nexus_web.backend.reconcile_web_host_event_operator_windows", fake_reconcile)
    _reconcile_event_operator_records(WebWindowRegistry())
    assert any(123 in pointers for pointers in reconciled)


def test_downloader_state_failure_does_not_break_layer_or_event_reconciliation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from nexus_web.host.lifecycle.runtime import _reconcile_event_operator_records
    from nexus_web.host.window.layer_coordination import _active_web_window_pointers

    port = _pumping_port(_FakeDownloaderPort())
    port.active_work_error = RuntimeError("downloader unavailable")
    get_web_host_draw_loop_state().downloader = port

    assert _active_web_window_pointers() == ()
    reconciled: list[set[int]] = []

    def record_reconcile(pointers: Iterable[int]) -> bool:
        reconciled.append(set(pointers))
        return True

    monkeypatch.setattr(
        "nexus_web.backend.reconcile_web_host_event_operator_windows",
        record_reconcile,
    )
    _reconcile_event_operator_records(WebWindowRegistry())
    assert reconciled == [set()]


def test_recovery_does_not_reread_request_after_another_host_removes_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from nexus_web.runtime_downloader.job_runtime import JobRecoveryScan

    controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    job = controller._jobs.create(
        source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip", confirm_start=True
    )
    scan = controller._jobs.scan()
    assert scan.resume_candidate is not None

    def scanned_then_removed() -> JobRecoveryScan:
        shutil.rmtree(model.job_paths_for(tmp_path / "jobs", job).job_dir)
        return scan

    monkeypatch.setattr(controller._jobs, "scan", scanned_then_removed)
    controller.prepare_recovery()
    controller.pump()
    assert controller.active_job_id is None
    assert not model.job_paths_for(tmp_path / "jobs", job).job_dir.exists()


def _click_card_button(controller: DownloaderController, services: _FakeServices, key: str) -> PanelEventResult:
    view = controller.panel_state()
    assert view is not None
    card = build_panel_model(view, scale=1.0, chinese=True, measure=services.measure_panel_text)
    button = next(item for item in card.buttons if item.key == key)
    cx = button.rect[0] + button.rect[2] / 2
    cy = button.rect[1] + button.rect[3] / 2
    assert controller.panel_event(
        window_pointer=view.window_pointer, area_pointer=view.area_pointer, x=cx, y=cy, kind="press"
    ).consumed
    return controller.panel_event(
        window_pointer=view.window_pointer, area_pointer=view.area_pointer, x=cx, y=cy, kind="release"
    )


def test_occupied_jobs_root_reports_reason_and_retries_online_and_offline_local_zip(tmp_path: Path) -> None:
    jobs_root = tmp_path / "jobs"
    jobs_root.write_text("blocking regular file", encoding="utf-8")
    services = _FakeServices()
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services)
    controller.notify_client_bound()

    # Online install reports directory_conflict with locatable jobs_root.
    assert controller.request_download() is model.ErrorCode.INSTALL
    view = controller.panel_state()
    assert view is not None and view.status is model.TaskStatus.PROMPT
    assert view.error_code is model.ErrorCode.INSTALL
    assert view.failure_reason == "directory_conflict"
    assert view.failure_location == str(jobs_root)
    assert _click_card_button(controller, services, "open_location_action").open_location == str(jobs_root)
    assert _click_card_button(controller, services, "details_action").copy_error is not None

    # Local ZIP install while forced offline preserves the original ZIP for Retry.
    services.online_allowed = False
    services.online_override = True
    zip_path = tmp_path / "offline-runtime.zip"
    zip_path.write_bytes(b"zip")
    assert controller.request_local_install(zip_path) is model.ErrorCode.INSTALL
    local_view = controller.panel_state()
    assert local_view is not None and local_view.status is model.TaskStatus.PROMPT
    assert local_view.failure_reason == "directory_conflict"
    assert local_view.failure_location == str(jobs_root)
    assert local_view.source is model.JobSource.LOCAL

    # After removing the blocking file, clicking Retry offline retries the exact original ZIP.
    jobs_root.unlink()
    _click_card_button(controller, services, "retry_action")
    assert controller.active_job_id is not None
    created = controller._jobs.read_request(controller.active_job_id)
    assert created.source is model.JobSource.LOCAL
    assert created.local_zip_path == str(zip_path)
    assert created.manifest_url is None


def _prepare_update_card(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    launcher: object,
) -> tuple[DownloaderController, _FakeServices, model.RuntimeArtifactTarget]:
    from nexus_web.runtime.availability.package.macos import expected_macos_runtime_identity
    from nexus_web.runtime_downloader import update_coordinator as update_coordinator_module
    from nexus_web.runtime_downloader.job_runtime import WorkerLauncher
    from nexus_web.runtime_downloader.transfer import runtime_artifact_target, source_key_for_manifest_url
    from qa.tests.runtime._runtime_fixtures import _artifact_for, _macos_zip

    def no_installation(_self: object) -> tuple[None, None]:
        return (None, None)

    monkeypatch.setattr(update_coordinator_module.UpdateCoordinator, "_current_installation", no_installation)
    expected = expected_macos_runtime_identity()
    identity = model.RuntimeCompatibilityIdentity(
        platform="macos",
        arch="arm64",
        cef_version=expected.cef_version,
        chromium_version=expected.chromium_version,
        web_protocol=expected.web_protocol,
        bridge_abi=expected.bridge_abi,
    )
    services = _FakeServices()
    services.runtime_available = True
    services.blocker_codes = ()
    controller = _controller(tmp_path, cast(WorkerLauncher, launcher), services, identity=identity)
    target = runtime_artifact_target(_artifact_for(_macos_zip(tmp_path)))
    assert services.manifest is not None
    key = (identity, source_key_for_manifest_url(services.manifest))
    assert controller._updates.accept_target(target, key=key)
    controller.notify_client_bound()
    return controller, services, target


def test_update_card_reports_occupied_and_permission_failures_and_retries(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import errno

    jobs_root = tmp_path / "jobs"
    jobs_root.write_text("blocker", encoding="utf-8")
    controller, services, target = _prepare_update_card(monkeypatch, tmp_path, _RecordingLauncher())

    assert controller.request_compatible_update() is model.ErrorCode.INSTALL
    view = controller.panel_state()
    assert view is not None and view.status is model.TaskStatus.UPDATE_AVAILABLE
    assert view.failure_reason == "directory_conflict"
    assert view.failure_location == str(jobs_root)
    assert controller.update_target == target

    # Permission error on create reports write failure on the update card.
    jobs_root.unlink()

    def deny_create(*_args: object, **_kwargs: object) -> str:
        raise PermissionError(errno.EACCES, "permission denied", str(jobs_root / ".lifecycle.lock"))

    with monkeypatch.context() as denied:
        denied.setattr(controller._jobs, "create", deny_create)
        assert controller.request_compatible_update() is model.ErrorCode.INSTALL
        denied_view = controller.panel_state()
        assert denied_view is not None and denied_view.status is model.TaskStatus.UPDATE_AVAILABLE
        assert denied_view.failure_reason == "write"
        assert denied_view.failure_location == str(jobs_root / ".lifecycle.lock")

    # Retrying after the blocker clears creates and starts the update job cleanly.
    _click_card_button(controller, services, "update_action")
    assert controller.active_job_id is not None
    assert controller.update_target is None


def test_update_card_launch_failure_adopts_created_job_and_retries_launch_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    class _ToggleLauncher:
        def __init__(self) -> None:
            self.fail = True
            self.launched: list[Path] = []

        def launch(self, argv: tuple[str, ...], *, job_dir: Path, stderr_path: Path) -> _FakeHandle:
            del argv, stderr_path
            if self.fail:
                raise OSError("worker spawn failed")
            self.launched.append(job_dir)
            return _FakeHandle(exit_code=None)

    launcher = _ToggleLauncher()
    controller, services, _target = _prepare_update_card(monkeypatch, tmp_path, launcher)

    assert controller.request_compatible_update() is model.ErrorCode.WORKER
    created = controller.active_job_id
    assert created is not None and controller.update_target is None
    view = controller.panel_state()
    assert view is not None and view.status is model.TaskStatus.ERROR and view.failure_reason == "worker"

    launcher.fail = False
    _click_card_button(controller, services, "retry_action")
    assert controller.active_job_id == created
    assert launcher.launched == [tmp_path / "jobs" / created]
    assert controller.prompt_error is None


def test_update_card_keeps_offer_when_jobs_root_is_replaced_between_create_and_start(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller, services, target = _prepare_update_card(monkeypatch, tmp_path, _RecordingLauncher())
    jobs_root = tmp_path / "jobs"
    real_start = controller._jobs.start

    def replace_then_start(job_id: str, *, offline_recovery: bool = False) -> None:
        shutil.rmtree(jobs_root)
        jobs_root.write_text("file replaced jobs root", encoding="utf-8")
        real_start(job_id, offline_recovery=offline_recovery)

    with monkeypatch.context() as replaced:
        replaced.setattr(controller._jobs, "start", replace_then_start)
        assert controller.request_compatible_update() is model.ErrorCode.INSTALL
    assert controller.active_job_id is None
    assert controller.update_target == target
    view = controller.panel_state()
    assert view is not None and view.status is model.TaskStatus.UPDATE_AVAILABLE
    assert view.failure_reason == "directory_conflict"
    assert view.failure_location == str(jobs_root)

    jobs_root.unlink()
    _click_card_button(controller, services, "update_action")
    assert controller.active_job_id is not None and controller.update_target is None


def test_worker_launch_and_stderr_permission_failures_preserve_created_job_stage(tmp_path: Path) -> None:
    import errno

    class _SwitchableLauncher:
        def __init__(self) -> None:
            self.error: Exception | None = None
            self.launched_job_dirs: list[Path] = []

        def launch(self, argv: tuple[str, ...], *, job_dir: Path, stderr_path: Path) -> _FakeHandle:
            del argv
            if self.error is not None:
                if isinstance(self.error, PermissionError) and self.error.filename == "STDERR":
                    raise PermissionError(errno.EACCES, "cannot open stderr", str(stderr_path))
                raise self.error
            self.launched_job_dirs.append(job_dir)
            return _FakeHandle(exit_code=None)

    services = _FakeServices()
    services.online_allowed = False
    launcher = _SwitchableLauncher()
    launcher.error = OSError("python executable unavailable")
    controller = _controller(tmp_path, launcher, services)
    controller.notify_client_bound()

    zip_path = tmp_path / "local.zip"
    zip_path.write_bytes(b"zip")
    assert controller.request_local_install(zip_path) is model.ErrorCode.WORKER
    created_job_id = controller.active_job_id
    assert created_job_id is not None
    view = controller.panel_state()
    assert view is not None and view.status is model.TaskStatus.ERROR
    assert view.error_code is model.ErrorCode.WORKER
    assert view.failure_reason == "worker"
    assert view.failure_location == str(tmp_path / "jobs" / created_job_id)

    # A stderr permission error on retry is classified as write instead of worker launch.
    launcher.error = PermissionError(errno.EACCES, "stderr denied", "STDERR")
    _click_card_button(controller, services, "retry_action")
    assert controller.active_job_id == created_job_id
    stderr_view = controller.panel_state()
    assert stderr_view is not None and stderr_view.error_code is model.ErrorCode.INSTALL
    assert stderr_view.failure_reason == "write"
    assert stderr_view.failure_location == str(tmp_path / "jobs" / created_job_id / "worker.stderr.log")

    # Once launch succeeds, Retry reuses the already-created job without recreating a duplicate.
    launcher.error = None
    _click_card_button(controller, services, "retry_action")
    assert controller.active_job_id == created_job_id
    assert launcher.launched_job_dirs == [tmp_path / "jobs" / created_job_id]
    assert controller.prompt_error is None


def test_existing_paused_job_displays_startup_failures_and_preserves_retry_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import errno

    services = _FakeServices()
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services)
    controller.notify_client_bound()
    old_job = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    controller._adopt_job(old_job)
    paths = model.job_paths_for(tmp_path / "jobs", old_job)
    model.write_job_state(
        paths.state_path,
        model.JobState(
            sequence=1,
            status=model.TaskStatus.PAUSED,
            stage=model.WorkStage.DOWNLOAD,
            source=model.JobSource.ONLINE,
            artifact_id="a",
            artifact_url="https://example.test/x.zip",
            local_zip_path=None,
            downloaded_bytes=128,
            total_bytes=1024,
            speed_bytes_per_second=0.0,
            prepared_dir=None,
            commit_started=False,
            error_code=None,
            error_message=None,
        ),
        durable=True,
    )

    # Picking a local ZIP while an existing job is paused reports storage failure on the job card
    # and retries that exact local ZIP offline rather than restarting the old online job.
    services.online_allowed = False
    new_zip = tmp_path / "replacement.zip"
    new_zip.write_bytes(b"zip")

    def deny_scan() -> object:
        raise PermissionError(errno.EACCES, "jobs unreadable", str(tmp_path / "jobs" / ".lifecycle.lock"))

    with monkeypatch.context() as denied:
        denied.setattr(controller._jobs, "scan", deny_scan)
        assert controller.request_local_install(new_zip) is model.ErrorCode.INSTALL
        view = controller.panel_state()
        assert view is not None and view.status is model.TaskStatus.ERROR
        assert view.failure_reason == "write"
        assert view.failure_location == str(tmp_path / "jobs" / ".lifecycle.lock")
        assert controller.active_job_id == old_job

    _click_card_button(controller, services, "retry_action")
    assert controller.active_job_id is not None and controller.active_job_id != old_job
    replacement = controller._jobs.read_request(controller.active_job_id)
    assert replacement.source is model.JobSource.LOCAL
    assert replacement.local_zip_path == str(new_zip)


def test_windows_local_path_and_repair_branch_startup_failures(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import errno

    from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
    from nexus_web.runtime_downloader.controller_contracts import DownloaderError

    win_identity = model.RuntimeCompatibilityIdentity(
        platform="windows",
        arch="x64",
        cef_version="cef-1",
        chromium_version="chr-1",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=1,
    )
    services = _FakeServices()
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services, identity=win_identity)
    controller.notify_client_bound()

    # Relative local path fails validation cleanly without pointing open_location at jobs_root.
    assert controller.request_local_install(Path("relative/runtime.zip")) is model.ErrorCode.INVALID_PACKAGE
    rel_view = controller.panel_state()
    assert rel_view is not None and rel_view.failure_reason == "invalid_package"
    assert rel_view.failure_location is None

    # Windows repair job with confirm_start=True reports abandon_job transaction conflict and keeps retry stage.
    win_zip = tmp_path / "windows-runtime.zip"
    win_zip.write_bytes(b"zip")
    assert controller.request_local_install(win_zip) is None
    job_id = controller.active_job_id
    assert job_id is not None and controller._jobs.read_request(job_id).confirm_start is True
    launcher.handle.exit_code = 1
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    model.write_job_state(
        paths.state_path,
        model.JobState(
            sequence=1,
            status=model.TaskStatus.ERROR,
            stage=model.WorkStage.INSTALL,
            source=model.JobSource.LOCAL,
            artifact_id=None,
            artifact_url=None,
            local_zip_path=str(win_zip),
            downloaded_bytes=0,
            total_bytes=None,
            speed_bytes_per_second=0.0,
            prepared_dir=None,
            commit_started=False,
            error_code=model.ErrorCode.INSTALL,
            error_message="install failed",
        ),
        durable=True,
    )

    abandon_calls = 0

    def fail_abandon(_job_id: str) -> None:
        nonlocal abandon_calls
        abandon_calls += 1
        raise DownloaderError("rollback still needs recovery", reason="transaction_conflict")

    with monkeypatch.context() as blocked:
        blocked.setattr(controller._install_orchestrator, "abandon_job", fail_abandon)
        _click_card_button(controller, services, "retry_action")
        view = controller.panel_state()
        assert view is not None and view.status is model.TaskStatus.ERROR
        assert view.failure_reason == "transaction_conflict"
        assert abandon_calls == 1

    # Retrying after the conflict clears still runs abandon_job before relaunching the worker.
    real_abandon = controller._install_orchestrator.abandon_job

    def record_abandon(target_job_id: str) -> None:
        nonlocal abandon_calls
        abandon_calls += 1
        real_abandon(target_job_id)

    monkeypatch.setattr(controller._install_orchestrator, "abandon_job", record_abandon)
    launcher.handle = _FakeHandle(exit_code=None)
    _click_card_button(controller, services, "retry_action")
    assert abandon_calls == 2
    assert controller.prompt_error is None

    # Windows legacy file-only CLI repair (confirm_start=False) fails cleanly if request rewrite is denied.
    cli_controller = _controller(tmp_path / "cli_win", _RecordingLauncher(), services, identity=win_identity)
    cli_controller.notify_client_bound()
    legacy_job = cli_controller._jobs.create(source=model.JobSource.LOCAL, local_zip_path=win_zip, confirm_start=False)
    cli_controller._adopt_job(legacy_job)

    def deny_write(_path: Path, _request: object) -> None:
        raise PermissionError(errno.EACCES, "request.json read-only", str(_path))

    monkeypatch.setattr("nexus_web.runtime_downloader.job_manager.write_job_request", deny_write)
    assert cli_controller._resume_active_job() is True
    cli_view = cli_controller.panel_state()
    assert cli_view is not None and cli_view.status is model.TaskStatus.ERROR
    assert cli_view.failure_reason == "write"
    assert cli_view.failure_location == str(tmp_path / "cli_win" / "jobs" / legacy_job / "request.json")


def test_mid_job_replaced_jobs_root_falls_back_to_prompt_and_preserves_local_zip(tmp_path: Path) -> None:
    services = _FakeServices()
    services.online_allowed = False
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services)
    controller.notify_client_bound()
    local_zip = tmp_path / "keep-local.zip"
    local_zip.write_bytes(b"zip")
    assert controller.request_local_install(local_zip) is None
    old_job = controller.active_job_id
    assert old_job is not None
    launcher.handle.exit_code = 0

    # Replace jobs directory with a regular file while the job is active.
    jobs_root = tmp_path / "jobs"
    shutil.rmtree(jobs_root)
    jobs_root.write_text("file replaced jobs dir", encoding="utf-8")

    assert controller._resume_active_job() is True
    assert controller.active_job_id is None
    view = controller.panel_state()
    assert view is not None and view.status is model.TaskStatus.PROMPT
    assert view.failure_reason == "directory_conflict"
    assert view.failure_location == str(jobs_root)

    jobs_root.unlink()
    _click_card_button(controller, services, "retry_action")
    assert controller.active_job_id is not None
    req = controller._jobs.read_request(controller.active_job_id)
    assert req.source is model.JobSource.LOCAL and req.local_zip_path == str(local_zip)
