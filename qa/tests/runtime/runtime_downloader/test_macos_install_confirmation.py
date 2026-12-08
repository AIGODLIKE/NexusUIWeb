from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from typing_extensions import override

from nexus_web.cef import process_control
from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.install_model import PublicRuntimeInstallError
from nexus_web.runtime.availability.package.macos import preserve_macos_download_marker, read_macos_download_marker
from nexus_web.runtime_downloader import compatible_update as updates
from nexus_web.runtime_downloader import install_orchestration, model
from nexus_web.runtime_downloader.controller import DownloaderController
from qa.tests.runtime._runtime_fixtures import (
    _controller,
    _FakeServices,
    _isolated_public_runtime_layout,
    _RecordingLauncher,
    _write_macos_app,
)


@pytest.mark.parametrize("reported, actual", (("current", "old"), ("old", "current"), ("current", None)))
def test_mac_start_confirmation_rejects_either_wrong_process_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reported: str, actual: str | None
) -> None:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    package = "nexus-web-ui-runtime-macos-arm64-current"
    app = layout.package_root(package)
    app.mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package)
    public_runtime.write_current_pointer(layout, package)
    expected = str(app / "Contents/MacOS/NexusWebUIRuntime")
    services = _FakeServices()
    services.helper_executable = expected if reported == "current" else "/old/NexusWebUIRuntime"
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    job = controller._jobs.create(source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip")
    request = controller._jobs.read_request(job)

    def kernel_path(_pid: int) -> str | None:
        return expected if actual == "current" else None if actual is None else "/old/NexusWebUIRuntime"

    monkeypatch.setattr(process_control, "macos_process_executable", kernel_path)
    assert not controller._install_orchestrator._started_helper_matches_current(
        request, services.helper_process_identity()
    )


@pytest.mark.parametrize("actual_kind", ("hard_link", "copy", "missing"))
def test_mac_signing_clone_must_be_the_selected_executable_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, actual_kind: str
) -> None:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    package = "nexus-web-ui-runtime-macos-arm64-current"
    expected = layout.package_root(package) / "Contents/MacOS/NexusWebUIRuntime"
    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"selected executable")
    public_runtime.write_ready_sentinel(layout, package)
    public_runtime.write_current_pointer(layout, package)
    clone = tmp_path / "code_sign_clone/Runtime"
    clone.parent.mkdir()
    if actual_kind == "hard_link":
        clone.hardlink_to(expected)
    elif actual_kind == "copy":
        shutil.copy2(expected, clone)
    services = _FakeServices()
    services.helper_executable = str(expected)
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    job = controller._jobs.create(source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip")
    request = controller._jobs.read_request(job)

    def kernel_executable(_pid: int) -> str:
        return str(clone)

    monkeypatch.setattr(process_control, "macos_process_executable", kernel_executable)

    assert controller._install_orchestrator._started_helper_matches_current(
        request, services.helper_process_identity()
    ) is (actual_kind == "hard_link")


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS system download markers")
def test_extraction_carries_download_marker_without_changing_zip(tmp_path: Path) -> None:
    source = tmp_path / "download.zip"
    source.write_bytes(b"immutable archive")
    marker = b"0083;00000000;NexusInstallTest;"
    subprocess.run(("/usr/bin/xattr", "-wx", "com.apple.quarantine", marker.hex(), str(source)), check=True)
    app = tmp_path / "Runtime.app"
    nested = app / "Contents/Frameworks/Subprocess.app"
    nested.mkdir(parents=True)
    with source.open("rb") as handle:
        preserve_macos_download_marker(handle.fileno(), app)
    for bundle in (app, nested):
        result = subprocess.run(
            ("/usr/bin/xattr", "-px", "com.apple.quarantine", str(bundle)), check=True, capture_output=True, text=True
        )
        assert bytes.fromhex(result.stdout) == marker
        assert read_macos_download_marker(bundle) == marker
    assert source.read_bytes() == b"immutable archive"


def test_windows_recovery_keeps_its_required_original_package_identity(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from nexus_web.runtime.availability.package.install import public_runtime_layout
    from nexus_web.runtime.availability.package.install_model import UPDATE_PENDING_FILENAME, PublicRuntimeInstallError
    from nexus_web.runtime_downloader.compatible_update import read_compatible_update_marker

    _isolated_public_runtime_layout(monkeypatch, tmp_path)
    layout = public_runtime_layout("windows", "x64")
    model.write_json_text_atomic(
        layout.root / UPDATE_PENDING_FILENAME,
        '{"schema_version":1,"transaction_id":"0123456789abcdef","old_package_id":null,"new_package_id":"new","phase":"switched"}',
        durable=True,
    )
    with pytest.raises(PublicRuntimeInstallError, match="identities"):
        read_compatible_update_marker(layout)


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS system download markers")
def test_copy_into_public_staging_preserves_download_markers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from nexus_web.runtime.availability.package.install import stage_runtime_package_source

    source = tmp_path / "source.app"
    nested = source / "Contents/Frameworks/Subprocess.app"
    nested.mkdir(parents=True)
    (source / "program").write_bytes(b"sealed candidate")
    markers = ((source, "0083;00000000;Main;"), (nested, "0083;00000000;Nested;"))
    for path, marker in markers:
        subprocess.run(("/usr/bin/xattr", "-w", "com.apple.quarantine", marker, str(path)), check=True)
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    staged, _transaction_id = stage_runtime_package_source(layout=layout, source_package_root=source)
    for path, marker in markers:
        copied = staged / layout.package_leaf_name / path.relative_to(source)
        result = subprocess.run(
            ("/usr/bin/xattr", "-p", "com.apple.quarantine", str(copied)), capture_output=True, text=True
        )
        assert result.returncode == 0 and result.stdout.strip() == marker


def test_mac_repair_saves_service_state_even_when_lightweight_probe_is_available(tmp_path: Path) -> None:
    class Services(_FakeServices):
        def __init__(self) -> None:
            super().__init__()
            self.saved: list[str] = []

        @override
        def snapshot_frame_broker(self, transaction_id: str) -> None:
            self.saved.append(transaction_id)

    services = Services()
    services.runtime_available = True
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    job = controller._jobs.create(
        source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip", confirm_start=True
    )
    model.write_job_state(
        model.job_paths_for(tmp_path / "jobs", job).state_path,
        model.JobState(
            sequence=1,
            status=model.TaskStatus.WAITING,
            stage=model.WorkStage.NONE,
            source=model.JobSource.LOCAL,
            artifact_id=None,
            artifact_url=None,
            local_zip_path=str(tmp_path / "runtime.zip"),
            downloaded_bytes=0,
            total_bytes=None,
            speed_bytes_per_second=0.0,
            prepared_dir=None,
            commit_started=False,
            error_code=None,
            error_message=None,
        ),
        durable=True,
    )
    controller._jobs.start(job)
    controller.allow_install_when_ready(job)
    assert services.saved == [job]
    assert services.stopped_helper == 1
    assert services.stopped_broker == 1


@pytest.fixture
def pending_install(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> tuple[DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher]:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    services = _FakeServices()
    services.start_helper_ok = False
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services)
    job = controller._jobs.create(
        source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip", confirm_start=True
    )
    controller._adopt_job(job)
    for package in ("original", "candidate"):
        package_id = "nexus-web-ui-runtime-macos-arm64-" + package
        app = layout.package_root(package_id)
        _write_macos_app(app)
        public_runtime.write_ready_sentinel(layout, package_id)
    old_id = "nexus-web-ui-runtime-macos-arm64-original"
    new_id = "nexus-web-ui-runtime-macos-arm64-candidate"
    saved = updates.rollback_transaction_path(layout, job) / old_id
    saved.parent.mkdir(parents=True)
    layout.version_dir(old_id).rename(saved)
    public_runtime.write_current_pointer(layout, new_id)
    updates._write_marker(layout, updates.CompatibleUpdateMarker(job, old_id, new_id, "switched"))
    model.write_job_state(
        model.job_paths_for(tmp_path / "jobs", job).state_path,
        model.JobState(
            sequence=1,
            status=model.TaskStatus.WAITING,
            stage=model.WorkStage.START,
            source=model.JobSource.LOCAL,
            artifact_id=None,
            artifact_url=None,
            local_zip_path=str(tmp_path / "runtime.zip"),
            downloaded_bytes=0,
            total_bytes=None,
            speed_bytes_per_second=0.0,
            prepared_dir=None,
            commit_started=True,
            error_code=None,
            error_message=None,
        ),
        durable=True,
    )
    controller._jobs.start(job)
    launcher.handle.exit_code = 0

    def download_marker(_app: Path) -> bytes:
        return b"0083;test;"

    monkeypatch.setattr(install_orchestration, "read_macos_download_marker", download_marker)
    controller.notify_client_bound()
    return controller, services, layout, job, launcher


def test_mac_approval_retains_one_candidate_and_retries_without_reinstall(
    monkeypatch: pytest.MonkeyPatch,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
) -> None:
    controller, services, layout, job, launcher = pending_install
    app = layout.package_root(public_runtime.read_current_pointer(layout).package_id)
    assert not controller.finalize_service_start(job)
    state = controller.panel_state()
    assert state is not None and state.macos_approval_pending
    assert app.is_dir() and updates.compatible_update_pending(layout)
    for _ in range(3):
        controller.pump()
        assert not controller.finalize_service_start(job)
    assert services.started_helper == 1
    assert state.failure_location == str(app.parent)

    def still_denied(candidate: Path) -> bool:
        assert candidate == app
        return True

    monkeypatch.setattr(services, "macos_execution_denied", still_denied)
    assert controller._retry_active_job()
    assert controller._install_orchestrator.waiting_for_macos_approval(job)
    assert public_runtime.read_current_pointer(layout).package_id == app.parent.name
    services.start_helper_ok = True
    services.helper_executable = str(app / "Contents/MacOS/NexusWebUIRuntime")

    def actual_executable(_pid: int) -> str | None:
        return services.helper_executable

    monkeypatch.setattr(process_control, "macos_process_executable", actual_executable)
    assert controller._retry_active_job()
    assert controller.active_job_id == job
    controller.pump()
    assert controller.active_job_id is None
    assert services.started_helper == 3 and len(launcher.launches) == 1
    assert app.is_dir() and not updates.compatible_update_pending(layout)
    assert not (layout.root / "rollback").exists()


@pytest.mark.parametrize("action", ("close", "deactivate", "retry_failure", "interrupted"))
def test_mac_approval_cancellation_and_failure_restore_original(
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
    action: str,
) -> None:
    controller, _services, layout, job, launcher = pending_install
    assert not controller.finalize_service_start(job)
    if action == "close":
        controller._panel_session._activate("close")
        assert controller.active_job_id is None
    elif action == "deactivate":
        controller.stop_for_host_deactivation()
        assert controller.active_job_id is None
    elif action == "interrupted":
        assert updates.recover_pending_compatible_update(layout).value == "rolled_back"
    else:
        assert controller._retry_active_job()
        snapshot = controller._job_snapshot(job)
        assert snapshot.error_code is model.ErrorCode.INSTALL and not snapshot.commit_started
    assert public_runtime.read_current_pointer(layout).package_id.endswith("-original")
    assert [path.name for path in layout.versions_dir.iterdir()] == ["nexus-web-ui-runtime-macos-arm64-original"]
    assert not updates.compatible_update_pending(layout)
    assert not (layout.root / "rollback").exists()
    if action == "retry_failure":
        # A subsequent retry installs again; it must not confirm the restored program.
        persisted = model.read_job_state(model.job_paths_for(controller._jobs._jobs_root, job).state_path)
        assert persisted.error_code is model.ErrorCode.INSTALL and not persisted.commit_started
        assert controller._retry_active_job()
        assert len(launcher.launches) == 2
        assert controller._install_orchestrator.service_failure(job) is None


@pytest.mark.parametrize("interrupted", (True, False, None))
def test_mac_rollback_remains_retryable_after_controller_restart(
    tmp_path: Path,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
    interrupted: bool | None,
) -> None:
    controller, _services, layout, job, _launcher = pending_install
    assert not controller.finalize_service_start(job)
    if interrupted is False:
        assert controller._retry_active_job()
    elif interrupted is None:
        assert updates.recover_pending_compatible_update(layout).value == "rolled_back"
    launcher = _RecordingLauncher()
    controller._install_orchestrator.release_transaction()
    restarted = _controller(tmp_path, launcher, _FakeServices())
    restarted.prepare_recovery()
    restarted.notify_client_bound()
    restarted.pump()
    assert restarted.active_job_id == job
    state = restarted._job_snapshot(job)
    assert state.error_code is model.ErrorCode.INSTALL and not state.commit_started
    assert public_runtime.read_current_pointer(layout).package_id.endswith("-original")
    assert restarted._retry_active_job()
    assert len(launcher.launches) == 1


def test_mac_confirmed_install_finishes_recovery_without_reinstall(
    tmp_path: Path,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
) -> None:
    _controller_before_exit, _services, layout, job, _launcher = pending_install
    _controller_before_exit._install_orchestrator.release_transaction()
    marker = updates.read_compatible_update_marker(layout)
    assert marker is not None
    updates._write_marker(layout, replace(marker, phase="confirmed"))
    launcher = _RecordingLauncher()
    services = _FakeServices()
    restarted = _controller(tmp_path, launcher, services)
    restarted.prepare_recovery()
    restarted.pump()
    assert restarted.active_job_id is None
    assert restarted._jobs.snapshot(job).status is model.TaskStatus.DONE
    restarted.pump()
    assert not restarted._recovery.has_work
    assert not launcher.launches and not services.reported_errors
    assert public_runtime.read_current_pointer(layout).package_id == marker.new_package_id
    assert [path.name for path in layout.versions_dir.iterdir()] == [marker.new_package_id]
    assert not updates.compatible_update_pending(layout)
    assert not (layout.root / "rollback").exists()


def test_confirmed_cleanup_retry_does_not_require_another_service_start(
    monkeypatch: pytest.MonkeyPatch,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
) -> None:
    controller, services, layout, job, _ = pending_install
    marker = updates.read_compatible_update_marker(layout)
    assert marker is not None
    with pytest.raises(PublicRuntimeInstallError, match="already confirmed"):
        updates.confirm_compatible_update(layout, transaction_id=job, cleanup_only=True)
    app = layout.package_root(marker.new_package_id)
    services.start_helper_ok = True
    services.helper_executable = str(app / "Contents/MacOS/NexusWebUIRuntime")

    def running_image(pid: int) -> str | None:
        assert pid == services.helper_pid
        return services.helper_executable

    monkeypatch.setattr(process_control, "macos_process_executable", running_image)

    def interrupted(_layout: public_runtime.PublicRuntimePackageLayout) -> None:
        raise OSError("cleanup interrupted")

    with monkeypatch.context() as cleanup:
        cleanup.setattr(updates, "_remove_marker", interrupted)
        controller.finalize_service_start(job)
        controller.pump()
    assert controller._install_orchestrator.service_failure_reason(job) == "cleanup"
    services.start_helper_ok = False
    assert controller._retry_active_job()
    assert controller.active_job_id is None and services.started_helper == 1
    assert not updates.compatible_update_pending(layout)


@pytest.mark.parametrize("restart", (True, False))
def test_completed_install_survives_job_cleanup_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
    restart: bool,
) -> None:
    controller, services, layout, job, _launcher = pending_install
    assert updates.confirm_compatible_update(layout, transaction_id=job)

    paths = model.job_paths_for(tmp_path / "jobs", job)
    completed = model.job_paths_for(tmp_path / "jobs/completed", job)

    def fail_cleanup(path: Path) -> None:
        assert path == completed.job_dir
        completed.state_path.unlink()
        completed.request_path.unlink()
        raise OSError("job cleanup interrupted")

    with monkeypatch.context() as cleanup:
        cleanup.setattr(shutil, "rmtree", fail_cleanup)
        with pytest.raises(OSError, match="job cleanup interrupted"):
            controller._jobs.complete(job)
    assert not paths.job_dir.exists() and completed.job_dir.is_dir()
    if restart:
        services = _FakeServices()
        controller = _controller(tmp_path, _RecordingLauncher(), services)
        controller.prepare_recovery()
    assert controller.has_active_work()
    controller.pump()
    assert controller.active_job_id is None
    assert not services.reported_errors and services.started_helper == 0
    assert not model.job_paths_for(tmp_path / "jobs", job).job_dir.exists()
    assert not completed.job_dir.parent.exists()
    assert public_runtime.read_current_pointer(layout).package_id.endswith("-candidate")


@pytest.mark.parametrize("failure", ("unmarked", "marker_error", "broker", "foreign_transaction"))
def test_mac_approval_is_not_offered_without_a_matching_marked_helper_failure(
    monkeypatch: pytest.MonkeyPatch,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
    failure: str,
) -> None:
    controller, services, layout, job, _launcher = pending_install
    if failure == "broker":
        services.activate_broker_ok = False
    elif failure == "foreign_transaction":
        marker = updates.read_compatible_update_marker(layout)
        assert marker is not None
        updates._write_marker(layout, replace(marker, transaction_id="1234567890abcdef"))
    elif failure == "unmarked":

        def no_marker(_app: Path) -> bytes | None:
            return None

        monkeypatch.setattr(install_orchestration, "read_macos_download_marker", no_marker)
    else:

        def unreadable(_app: Path) -> bytes | None:
            raise PermissionError("cannot read download marker")

        monkeypatch.setattr(install_orchestration, "read_macos_download_marker", unreadable)
    assert not controller.finalize_service_start(job)
    assert not controller._install_orchestrator.waiting_for_macos_approval(job)
    if failure == "marker_error":
        assert services.reported_errors
    if failure != "foreign_transaction":
        assert public_runtime.read_current_pointer(layout).package_id.endswith("-original")


def test_mac_approval_failed_cancel_keeps_visible_recovery_state(
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
) -> None:
    controller, services, layout, job, _launcher = pending_install
    assert not controller.finalize_service_start(job)
    services.runtime_in_use = True
    with pytest.raises(RuntimeError, match="rollback still needs recovery"):
        controller._panel_session._activate("close")
    assert controller.active_job_id == job and controller._panel_session.visible
    assert updates.compatible_update_pending(layout)


def test_mac_identity_confirmation_waits_for_the_next_pump(
    monkeypatch: pytest.MonkeyPatch,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
) -> None:
    controller, services, layout, job, _launcher = pending_install
    services.start_helper_ok = True
    app = layout.package_root(public_runtime.read_current_pointer(layout).package_id)
    executable = str(app / "Contents/MacOS/NexusWebUIRuntime")
    services.helper_executable = executable
    queried: list[int] = []

    def actual_executable(pid: int) -> str:
        queried.append(pid)
        return executable

    monkeypatch.setattr(process_control, "macos_process_executable", actual_executable)
    assert not controller.finalize_service_start(job)
    assert not queried and controller.active_job_id == job
    controller.pump()
    assert queried == [4242]
    assert controller.active_job_id is None and services.started_helper == 1
    assert not updates.compatible_update_pending(layout)


@pytest.mark.parametrize("settles", (True, False))
def test_mac_kernel_clone_is_rechecked_once_without_accepting_a_wrong_program(
    monkeypatch: pytest.MonkeyPatch,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
    settles: bool,
) -> None:
    controller, services, layout, job, _launcher = pending_install
    services.start_helper_ok = True
    app = layout.package_root(public_runtime.read_current_pointer(layout).package_id)
    executable = str(app / "Contents/MacOS/NexusWebUIRuntime")
    services.helper_executable = executable
    queries: list[int] = []

    def actual_executable(pid: int) -> str:
        queries.append(pid)
        return executable if settles and len(queries) > 1 else "/system/code_sign_clone/Runtime"

    monkeypatch.setattr(process_control, "macos_process_executable", actual_executable)
    assert not controller.finalize_service_start(job)
    controller.pump()
    assert controller.active_job_id == job and len(queries) == 1
    assert updates.compatible_update_pending(layout)
    controller.pump()
    assert len(queries) == 2 and services.started_helper == 1
    assert not updates.compatible_update_pending(layout)
    if settles:
        assert controller.active_job_id is None
    else:
        assert controller._job_snapshot(job).error_code is model.ErrorCode.INSTALL
        assert public_runtime.read_current_pointer(layout).package_id.endswith("-original")


def test_second_controller_does_not_take_over_live_start_confirmation(
    tmp_path: Path,
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
) -> None:
    original, _services, layout, job, _launcher = pending_install
    assert not original.finalize_service_start(job)
    marker = updates.read_compatible_update_marker(layout)
    observer = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    observer.prepare_recovery()
    observer.pump()
    assert updates.read_compatible_update_marker(layout) == marker
    assert public_runtime.read_current_pointer(layout).package_id.endswith("-candidate")
    assert observer.active_job_id is None
    original._install_orchestrator.release_transaction()
    observer.pump()
    assert public_runtime.read_current_pointer(layout).package_id.endswith("-original")
    assert observer.active_job_id == job


def test_stopped_install_error_finishes_its_pending_rollback(
    pending_install: tuple[
        DownloaderController, _FakeServices, public_runtime.PublicRuntimePackageLayout, str, _RecordingLauncher
    ],
) -> None:
    controller, _services, layout, job, _launcher = pending_install
    path = model.job_paths_for(controller._jobs._jobs_root, job).state_path
    state = model.read_job_state(path)
    model.write_job_state(
        path,
        replace(
            state,
            sequence=state.sequence + 1,
            status=model.TaskStatus.ERROR,
            stage=model.WorkStage.INSTALL,
            error_code=model.ErrorCode.INSTALL,
            error_message="installation and first rollback were interrupted",
        ),
        durable=True,
    )
    controller.reconcile_worker_exit(job)
    assert not updates.compatible_update_pending(layout)
    assert public_runtime.read_current_pointer(layout).package_id.endswith("original")
    retriable = model.read_job_state(path)
    assert retriable.error_code is model.ErrorCode.INSTALL and not retriable.commit_started
