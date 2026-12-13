from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, replace
from pathlib import Path

import pytest

from nexus_web.cef.helper_state import HelperStateIdentity, write_helper_state
from nexus_web.identity.paths import WebDataScope, runtime_helper_data_paths_for_scope
from nexus_web.runtime.availability.package import install as public_install
from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from nexus_web.runtime.availability.package.install_model import (
    PublicRuntimeInstallError,
    read_install_pending_marker,
)
from nexus_web.runtime_downloader import install as downloader_install
from nexus_web.runtime_downloader import model, worker
from nexus_web.runtime_downloader.controller import (
    DownloaderError,
    InstallGate,
    JobBusyError,
)
from nexus_web.runtime_downloader.install import InstallHooks, run_install_stage
from nexus_web.runtime_downloader.model import JobSource
from nexus_web.runtime_downloader.package import PackageArtifactInput, prepare_runtime_package
from nexus_web.runtime_downloader.prepared_package import (
    PackageError,
    PackageHooks,
    PreparedRuntimePackage,
    read_prepared_package,
    write_prepared_package,
)
from qa.tests.runtime._runtime_fixtures import (
    _MACOS_TOP_ROOT,
    _controller,
    _FakeHandle,
    _FakeServices,
    _macos_zip,
    _RecordingLauncher,
    _repair_archive,
    _windows_zip,
    _write_job,
)
from qa.tests.runtime._runtime_fixtures import (
    _isolated_public_runtime_layout as _layout,
)

_PACKAGE_VERSION = "0.1.0"


def _identity() -> model.RuntimeCompatibilityIdentity:
    from nexus_web.runtime.availability.package import macos as macos_package

    macos_expected = macos_package.expected_macos_runtime_identity()
    return model.RuntimeCompatibilityIdentity(
        platform="macos",
        arch="arm64",
        cef_version=macos_expected.cef_version,
        chromium_version=macos_expected.chromium_version,
        web_protocol=macos_expected.web_protocol,
        bridge_abi=macos_expected.bridge_abi,
    )


def _windows_identity() -> model.RuntimeCompatibilityIdentity:
    from nexus_web.runtime.availability.package import windows as windows_package

    expected = windows_package.expected_windows_runtime_identity()
    return model.RuntimeCompatibilityIdentity(
        platform="windows",
        arch="x64",
        cef_version=expected.cef_version,
        chromium_version=expected.chromium_version,
        web_protocol=expected.web_protocol,
        bridge_abi=expected.bridge_abi,
    )


def _no_published_hook(platform: str) -> None:
    del platform


def _published_hook_for_test(platform: str) -> None:
    _no_published_hook(platform)


@pytest.fixture
def skip_codesign(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._published_package_hook", _published_hook_for_test)


class _HooksRecorder:
    def __init__(self) -> None:
        self.stages: list[model.WorkStage] = []
        self.lock_waits = 0
        self.commit_started = 0
        self.installed = 0
        self.marker_present_at_commit: bool | None = None
        self.layout: public_runtime.PublicRuntimePackageLayout | None = None

    def hooks(self) -> InstallHooks:
        return InstallHooks(
            check_control=lambda stage: None,
            report_stage=self._report_stage,
            report_lock_wait=self._report_lock_wait,
            report_commit_started=self._report_commit_started,
            report_installed=self._report_installed,
            sleep=lambda seconds: None,
            monotonic=time.monotonic,
        )

    def _report_stage(self, stage: model.WorkStage) -> None:
        self.stages.append(stage)

    def _report_lock_wait(self) -> None:
        self.lock_waits += 1

    def _report_commit_started(self) -> None:
        self.commit_started += 1
        if self.layout is not None:
            self.marker_present_at_commit = read_install_pending_marker(self.layout) is not None

    def _report_installed(self) -> None:
        self.installed += 1


def _prepared(
    layout: public_runtime.PublicRuntimePackageLayout,
    tmp_path: Path,
    *,
    job_id: str,
    sign: bool = True,
) -> PreparedRuntimePackage:
    del sign
    zip_path = _macos_zip(tmp_path / job_id)
    return prepare_runtime_package(
        zip_path=zip_path,
        source=JobSource.LOCAL,
        layout=layout,
        job_id=job_id,
        identity=_identity(),
        artifact=PackageArtifactInput(),
        hooks=PackageHooks(check_control=lambda stage: None, report_stage=lambda stage: None),
    )


def _single_version_id(layout: public_runtime.PublicRuntimePackageLayout) -> str:
    entries = [path.name for path in layout.versions_dir.iterdir()]
    assert len(entries) == 1
    return entries[0]


def _install_repair_archive(layout: public_runtime.PublicRuntimePackageLayout, archive: Path, job_id: str) -> str:
    from nexus_web.runtime_downloader.update_model import runtime_requirement

    identity = _identity() if layout.platform_name == "macos" else _windows_identity()
    requirement = runtime_requirement(identity)
    prepared = prepare_runtime_package(
        zip_path=archive,
        source=JobSource.LOCAL,
        layout=layout,
        job_id=job_id,
        identity=requirement,
        artifact=PackageArtifactInput(),
        hooks=PackageHooks(check_control=lambda _: None, report_stage=lambda _: None),
    )
    run_install_stage(
        layout=layout, prepared=prepared, transaction_id=job_id, requirement=requirement, hooks=_HooksRecorder().hooks()
    )
    return prepared.package_id


@pytest.mark.parametrize(
    "pointer_state,outcome",
    [
        ("valid", "start_failure"),
        ("absent", "start_failure"),
        ("invalid", "start_failure"),
        ("invalid", "restart"),
        ("absent", "frame_failure"),
        ("valid", "confirmed"),
    ],
)
def test_windows_blender_repair_waits_for_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skip_codesign: None, pointer_state: str, outcome: str
) -> None:
    from nexus_web.runtime.availability.package import windows
    from nexus_web.runtime_downloader.compatible_update import read_compatible_update_marker
    from nexus_web.runtime_downloader.update_model import runtime_requirement

    _layout(monkeypatch, tmp_path)
    layout = public_install.public_runtime_layout("windows", "x64")
    with monkeypatch.context() as old_host:
        old_host.setattr(windows, "CURRENT_WEB_PROTOCOL", windows.CURRENT_WEB_PROTOCOL - 1)
        archive = _repair_archive(tmp_path / "previous", layout, "0.2.20")
        previous = _install_repair_archive(layout, archive, "0123456789abcdef")
    path = layout.current_pointer_path
    if pointer_state == "absent":
        path.unlink()
    elif pointer_state == "invalid":
        path.write_bytes(b"\xffbroken")
    original_pointer = path.read_bytes() if path.exists() else None
    exe = layout.package_root(previous) / windows.WINDOWS_HELPER_EXE_NAME
    original_exe = exe.read_bytes()

    candidate = _repair_archive(tmp_path / "candidate", layout, "0.2.21")
    launcher, services = _RecordingLauncher(), _FakeServices()
    ctl = _controller(tmp_path, launcher, services, identity=runtime_requirement(_windows_identity()))
    legacy_request = None
    if outcome == "restart":
        legacy = ctl._jobs.create(source=JobSource.LOCAL, local_zip_path=candidate)
        legacy_request = ctl._jobs.read_request(legacy)
    assert ctl.request_local_install(candidate) is None
    job = ctl.active_job_id
    assert job is not None and ctl._jobs.read_request(job).confirm_start
    if legacy_request is not None:
        assert ctl._jobs.read_request(job) == replace(legacy_request, confirm_start=True)
    paths = model.job_paths_for(tmp_path / "jobs", job)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.INSTALL_ALLOWED))
    worker.run_worker(paths.job_dir, os.getpid(), allow_network=False)
    launcher.handle.exit_code = 0
    assert ctl._job_snapshot(job).commit_started
    assert public_runtime.read_current_pointer(layout).package_id != previous
    assert read_compatible_update_marker(layout) is not None
    if outcome == "restart":
        ctl._install_orchestrator.release_transaction()
        restarted = _controller(
            tmp_path, _RecordingLauncher(), services, identity=runtime_requirement(_windows_identity())
        )
        restarted._install_orchestrator.recover_pending_update()
    elif outcome == "start_failure":
        services.start_helper_ok = False
        assert not ctl.finalize_service_start(job)
    else:
        services.helper_executable = str(
            layout.package_root(public_runtime.read_current_pointer(layout).package_id)
            / windows.WINDOWS_HELPER_EXE_NAME
        )

        def correct_image(_platform: str, _pid: int, reported: str, expected: Path) -> bool:
            return Path(reported) == expected

        def waiting_for_frame(_job: str, _pid: int) -> bool:
            return False

        monkeypatch.setattr("nexus_web.runtime_downloader.install_orchestration._matches_process_image", correct_image)
        monkeypatch.setattr(services, "poll_update_confirmation", waiting_for_frame)
        assert not ctl.finalize_service_start(job)
        assert read_compatible_update_marker(layout) is not None
        if outcome == "confirmed":
            monkeypatch.setattr(services, "poll_update_confirmation", _FakeServices().poll_update_confirmation)
            assert ctl.finalize_service_start(job)
            assert read_compatible_update_marker(layout) is None
            assert _single_version_id(layout) != previous
            return

        def failed_frame(_job: str, _pid: int) -> bool:
            raise RuntimeError("could not draw a frame")

        monkeypatch.setattr(services, "poll_update_confirmation", failed_frame)
        assert not ctl.finalize_service_start(job)
    assert (path.read_bytes() if path.exists() else None) == original_pointer
    assert _single_version_id(layout) == previous and exe.read_bytes() == original_exe
    assert read_compatible_update_marker(layout) is None


@pytest.mark.parametrize("platform", ["macos", "windows"])
@pytest.mark.parametrize("candidate_version", ["0.2.20", None, "0.2.21"])
def test_repair_keeps_shared_release_across_interface_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skip_codesign: None, platform: str, candidate_version: str | None
) -> None:
    from nexus_web.runtime.availability.package import macos, macos_identity, windows
    from nexus_web.runtime_downloader.update_model import runtime_requirement

    _layout(monkeypatch, tmp_path)
    identity = _identity if platform == "macos" else _windows_identity
    layout = public_install.public_runtime_layout(platform, identity().arch)
    native = public_install.native_layout_for_public_runtime(platform, layout.arch)
    with monkeypatch.context() as newer_host:
        for module in (macos, macos_identity) if platform == "macos" else (windows,):
            newer_host.setattr(module, "CURRENT_WEB_PROTOCOL", module.CURRENT_WEB_PROTOCOL + 1)
        archive = _repair_archive(tmp_path / "new", layout, "0.2.21")
        installed = _install_repair_archive(layout, archive, "0123456789abcdef")
        assert public_install.current_package_deep_usable(layout=layout, native_layout=native) == installed
    assert public_install.current_package_deep_usable(layout=layout, native_layout=native) is None
    local = _repair_archive(tmp_path / "older", layout, candidate_version)
    ctl = _controller(tmp_path, _RecordingLauncher(), identity=runtime_requirement(identity()))
    job = ctl._jobs.create(source=JobSource.LOCAL, local_zip_path=local)
    paths = model.job_paths_for(tmp_path / "jobs", job)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.INSTALL_ALLOWED))
    worker.run_worker(paths.job_dir, os.getpid(), allow_network=False)
    snapshot = ctl._job_snapshot(job)
    assert public_runtime.read_current_pointer(layout).package_id == installed
    assert _single_version_id(layout) == installed
    assert snapshot.error_code is model.ErrorCode.INCOMPATIBLE and not snapshot.commit_started
    assert snapshot.failure_reason == "shared_release_protected"


@pytest.mark.parametrize(
    "candidate_version,has_origin,allowed",
    [("0.2.20", False, False), ("0.2.21", False, False), ("0.2.21", True, True), ("0.2.22", False, True)],
)
@pytest.mark.parametrize("damage", ["missing_ready", "missing_pointer", "invalid_pointer"])
def test_repair_of_damaged_install_uses_the_recorded_release(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skip_codesign: None,
    candidate_version: str,
    has_origin: bool,
    allowed: bool,
    damage: str,
) -> None:
    from nexus_web.runtime.availability.package.origin import origin_path

    layout = _layout(monkeypatch, tmp_path)
    original = _repair_archive(tmp_path / "original", layout, "0.2.21")
    installed = _install_repair_archive(layout, original, "0123456789abcdef")
    if damage == "missing_ready":
        layout.ready_path(installed).unlink()
    elif damage == "missing_pointer":
        layout.current_pointer_path.unlink()
    else:
        layout.current_pointer_path.write_text("invalid")
    pointer = layout.current_pointer_path
    original_pointer = pointer.read_bytes() if pointer.exists() else None
    if not has_origin:
        origin_path(layout, installed).unlink()
    candidate = (
        original
        if candidate_version == "0.2.21"
        else _repair_archive(tmp_path / "candidate", layout, candidate_version)
    )
    if allowed:
        replacement = _install_repair_archive(layout, candidate, "ffeeddccbbaa9988")
        assert replacement != installed and _single_version_id(layout) == replacement
        native = public_install.native_layout_for_public_runtime(layout.platform_name, layout.arch)
        assert public_install.current_package_deep_usable(layout=layout, native_layout=native) == replacement
    else:
        with pytest.raises(PackageError, match="Keeping shared runtime"):
            _install_repair_archive(layout, candidate, "ffeeddccbbaa9988")
        assert _single_version_id(layout) == installed
        assert (pointer.read_bytes() if pointer.exists() else None) == original_pointer


@pytest.mark.parametrize("platform", ["macos", "windows"])
@pytest.mark.parametrize("damaged_version", [None, "invalid", "0.2.1", "0.2.93", "bad_checksum"])
def test_damaged_release_record_requires_original_zip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skip_codesign: None, platform: str, damaged_version: str | None
) -> None:
    from nexus_web.runtime.availability.package.metadata import runtime_release_relative_path
    from nexus_web.runtime.availability.package.origin import origin_path

    _layout(monkeypatch, tmp_path)
    identity = _identity() if platform == "macos" else _windows_identity()
    layout = public_install.public_runtime_layout(platform, identity.arch)
    original = _repair_archive(tmp_path / "original", layout, "0.2.23", card_encoding="utf-8-sig")
    installed = _install_repair_archive(layout, original, "0123456789abcdef")
    release = layout.package_root(installed) / runtime_release_relative_path(platform)
    if damaged_version is None:
        release.unlink()
    elif damaged_version == "bad_checksum":
        card = release.with_name("nexus_web_ui_runtime.json")
        payload = json.loads(card.read_text(encoding="utf-8-sig"))
        key = runtime_release_relative_path(platform).as_posix()
        payload["file_sha256"][key] = "damaged"
        card.write_text(json.dumps(payload), encoding="utf-8-sig")
    else:
        release.write_text(json.dumps({"schema_version": 1, "version": damaged_version}), encoding="utf-8")

    pointer = layout.current_pointer_path.read_bytes()
    older = _repair_archive(tmp_path / "older", layout, "0.2.22")
    newer = _repair_archive(tmp_path / "newer", layout, "0.2.94")
    origin = origin_path(layout, installed)
    receipt = origin.read_bytes()
    for archive in (older, newer, original):
        if archive == original:
            origin.unlink()
        with pytest.raises(PackageError) as error:
            _install_repair_archive(layout, archive, "ffeeddccbbaa9988")
        assert error.value.code is model.ErrorCode.INCOMPATIBLE
        assert error.value.reason == "shared_release_unverified"
        assert read_install_pending_marker(layout) is None
        assert _single_version_id(layout) == installed
        assert layout.current_pointer_path.read_bytes() == pointer

    origin.write_bytes(receipt)
    restored = _install_repair_archive(layout, original, "ffeeddccbbaa9988")
    native = public_install.native_layout_for_public_runtime(platform, layout.arch)
    assert restored != installed and _single_version_id(layout) == restored
    assert public_install.current_package_deep_usable(layout=layout, native_layout=native) == restored


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_repair_upgrades_genuinely_unnumbered_runtime(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, skip_codesign: None, platform: str
) -> None:
    _layout(monkeypatch, tmp_path)
    identity = _identity() if platform == "macos" else _windows_identity()
    layout = public_install.public_runtime_layout(platform, identity.arch)
    legacy = _install_repair_archive(layout, _repair_archive(tmp_path / "legacy", layout, None), "0123456789abcdef")
    layout.ready_path(legacy).unlink()
    replacement = _repair_archive(tmp_path / "new", layout, "0.2.23")
    installed = _install_repair_archive(layout, replacement, "ffeeddccbbaa9988")
    native = public_install.native_layout_for_public_runtime(platform, layout.arch)
    assert installed != legacy and _single_version_id(layout) == installed
    assert public_install.current_package_deep_usable(layout=layout, native_layout=native) == installed


@pytest.mark.parametrize(("handoff", "committed"), [(False, False), (True, False), (True, True)])
def test_resumed_exact_repair_keeps_other_usable_build(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    skip_codesign: None,
    handoff: bool,
    committed: bool,
) -> None:
    from dataclasses import replace

    from nexus_web.runtime.availability.package import macos
    from nexus_web.runtime_downloader.update_model import runtime_requirement

    layout = _layout(monkeypatch, tmp_path)
    legacy = _identity()
    original = _macos_zip(tmp_path / "original")
    old = _controller(tmp_path, _RecordingLauncher(), identity=legacy)
    job = old._jobs.create(source=JobSource.LOCAL, local_zip_path=original)
    other = replace(
        macos.expected_macos_runtime_identity(),
        cef_version="150.0.99+gfixture+chromium-150.0.9999.1",
        chromium_version="150.0.9999.1",
    )
    with monkeypatch.context() as setup:
        setup.setattr(macos, "expected_macos_runtime_identity", lambda: other)
        active = _prepared(layout, tmp_path, job_id="0123456789abcdef")
    run_install_stage(layout=layout, prepared=active, transaction_id="0123456789abcdef", hooks=_HooksRecorder().hooks())
    services = _FakeServices()
    current = _controller(tmp_path, _RecordingLauncher(), services, identity=runtime_requirement(legacy))
    candidate = current._jobs.scan().resume_candidate
    assert candidate is not None and candidate.job_id == job
    paths = model.job_paths_for(tmp_path / "jobs", job)
    current._adopt_job(job)
    if handoff:
        # A previous worker already left an otherwise usable runtime waiting for startup.
        _snapshot_state(
            tmp_path, job, status=model.TaskStatus.WAITING, stage=model.WorkStage.START, commit_started=committed
        )
        executable = str(layout.package_root(active.package_id) / "Contents/MacOS/NexusWebUIRuntime")
        services.helper_executable = executable

        def process_executable(_pid: int) -> str:
            return executable

        monkeypatch.setattr("nexus_web.cef.process_control.macos_process_executable", process_executable)
        assert not current.finalize_service_start(job)
    else:
        model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.INSTALL_ALLOWED))
        worker.run_worker(paths.job_dir, os.getpid(), allow_network=False)
    snapshot = current._job_snapshot(job)
    assert snapshot.failure_reason == "legacy_runtime_mismatch"
    peer = _controller(tmp_path, _RecordingLauncher(), identity=runtime_requirement(legacy))
    if committed:
        assert snapshot.error_code is model.ErrorCode.START and snapshot.commit_started
        assert not peer._install_orchestrator.claim_transaction(None)
        assert current.request_local_install(original) is model.ErrorCode.IN_USE
        assert peer.request_local_install(original) is model.ErrorCode.IN_USE
        assert current._jobs.snapshot(job).stage is model.WorkStage.START
        current.stop_for_host_deactivation()
        return
    assert snapshot.error_code is model.ErrorCode.INCOMPATIBLE and not snapshot.commit_started
    for _ in range(2):
        current.pump()
        assert not current.finalize_service_start(job)
        assert peer._install_orchestrator.claim_transaction(None)
        peer._install_orchestrator.release_transaction()
    peer.prepare_recovery()
    peer.pump()
    assert peer.active_job_id == job
    assert peer._job_snapshot(job).failure_reason == "legacy_runtime_mismatch"
    assert current._install_orchestrator.claim_transaction(None)
    assert peer.request_local_install(original) is model.ErrorCode.IN_USE
    candidate = peer._jobs.scan().resume_candidate
    assert candidate is not None and candidate.job_id == job
    current._install_orchestrator.release_transaction()
    assert peer.request_local_install(original) is None
    replacement = peer.active_job_id
    assert replacement is not None and replacement != job
    assert peer._jobs.read_request(replacement).identity == runtime_requirement(legacy)
    current.pump()
    assert current.active_job_id is None
    assert public_runtime.read_current_pointer(layout).package_id == active.package_id


def test_changed_local_file_picker_starts_a_new_offline_selection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _layout(monkeypatch, tmp_path)
    ctl = _controller(tmp_path, _RecordingLauncher(), identity=_identity())
    local = tmp_path / "selected.zip"
    local.write_bytes(b"invalid")
    job = ctl._jobs.create(source=JobSource.LOCAL, local_zip_path=local)
    ctl._adopt_job(job)
    paths = model.job_paths_for(tmp_path / "jobs", job)
    worker.run_worker(paths.job_dir, os.getpid(), allow_network=False)
    local.write_bytes(_macos_zip(tmp_path / "valid").read_bytes())
    worker.run_worker(paths.job_dir, os.getpid(), allow_network=False)
    snapshot = ctl._job_snapshot(job)
    assert snapshot.error_code is model.ErrorCode.TARGET_CHANGED
    ctl._pump_active_job(job, snapshot)
    assert ctl.active_job_id == job
    assert ctl._panel_session._activate("reselect_action")
    assert ctl.request_local_install(local) is None
    assert ctl.active_job_id is not None and ctl.active_job_id != job
    new = ctl._jobs.read_request(ctl.active_job_id)
    assert new.source is JobSource.LOCAL and new.manifest_url is None and new.local_zip_path == str(local)


def test_install_stage_commits_single_version_with_ordered_commit_started(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    skip_codesign: None,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    prepared = _prepared(layout, tmp_path, job_id="0123456789abcdef")
    recorder = _HooksRecorder()
    recorder.layout = layout

    run_install_stage(
        layout=layout,
        prepared=prepared,
        transaction_id="0123456789abcdef",
        hooks=recorder.hooks(),
    )

    assert recorder.commit_started == 1
    assert recorder.marker_present_at_commit is True
    assert recorder.installed == 1
    current = public_runtime.read_current_pointer(layout)
    assert current.package_id == prepared.package_id
    assert _single_version_id(layout) == prepared.package_id
    assert read_install_pending_marker(layout) is None
    assert public_runtime.resolve_current_runtime_package(layout).status.name == "AVAILABLE"


def test_install_stage_blocks_on_usage_lease_then_retries(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    skip_codesign: None,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    first = _prepared(layout, tmp_path, job_id="0123456789abcdef")
    run_install_stage(layout=layout, prepared=first, transaction_id="0123456789abcdef", hooks=_HooksRecorder().hooks())

    second = _prepared(layout, tmp_path, job_id="ffeeddccbbaa9988")
    layout.ready_path(first.package_id).unlink()
    holder = SystemFileLock(layout.root / "usage" / first.package_id / "0011223344556677.lock")
    holder.acquire()
    try:
        with pytest.raises(PackageError) as excinfo:
            run_install_stage(
                layout=layout, prepared=second, transaction_id="ffeeddccbbaa9988", hooks=_HooksRecorder().hooks()
            )
        assert excinfo.value.code is model.ErrorCode.IN_USE
        assert second.staging_path.is_dir()
        assert public_runtime.read_current_pointer(layout).package_id == first.package_id
    finally:
        holder.release()

    run_install_stage(layout=layout, prepared=second, transaction_id="ffeeddccbbaa9988", hooks=_HooksRecorder().hooks())
    assert public_runtime.read_current_pointer(layout).package_id == second.package_id
    assert _single_version_id(layout) == second.package_id


def test_install_stage_blocks_on_proven_legacy_helper(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    skip_codesign: None,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    prepared = _prepared(layout, tmp_path, job_id="0123456789abcdef")
    scope = WebDataScope(runtime_id="runtime.legacy")
    helper_paths = runtime_helper_data_paths_for_scope(scope)
    helper_paths.state_dir.mkdir(parents=True, exist_ok=True)
    token = f"token-{os.getpid()}"
    process = subprocess.Popen(
        (sys.executable, "-c", "import time; time.sleep(30)", f"--nexus-web-ui-process-token={token}"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        write_helper_state(
            helper_paths,
            HelperStateIdentity(
                runtime_id="runtime.legacy",
                helper_pid=process.pid,
                helper_process_group=None,
                host_pid=os.getpid(),
                executable=Path(sys.executable),
                process_token=token,
            ),
        )
        with pytest.raises(PackageError) as excinfo:
            run_install_stage(
                layout=layout, prepared=prepared, transaction_id="0123456789abcdef", hooks=_HooksRecorder().hooks()
            )
        assert excinfo.value.code is model.ErrorCode.IN_USE
    finally:
        process.kill()
        process.wait()


def test_install_stage_skips_when_current_became_usable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    skip_codesign: None,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    first = _prepared(layout, tmp_path, job_id="0123456789abcdef")
    run_install_stage(layout=layout, prepared=first, transaction_id="0123456789abcdef", hooks=_HooksRecorder().hooks())

    second = _prepared(layout, tmp_path, job_id="ffeeddccbbaa9988")
    recorder = _HooksRecorder()
    run_install_stage(layout=layout, prepared=second, transaction_id="ffeeddccbbaa9988", hooks=recorder.hooks())

    assert recorder.installed == 1
    assert recorder.commit_started == 0
    assert not second.staging_path.exists()
    assert public_runtime.read_current_pointer(layout).package_id == first.package_id
    assert _single_version_id(layout) == first.package_id


def test_install_stage_revalidates_current_changed_before_lock(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    skip_codesign: None,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    candidate = _prepared(layout, tmp_path, job_id="0123456789abcdef")
    competing = _prepared(layout, tmp_path, job_id="ffeeddccbbaa9988")
    recorder = _HooksRecorder()
    original_acquire = downloader_install._acquire_install_lock
    publish_competing = True

    def acquire_after_competing_install(
        target_layout: public_runtime.PublicRuntimePackageLayout,
        hooks: InstallHooks,
    ) -> SystemFileLock:
        nonlocal publish_competing
        if publish_competing:
            publish_competing = False
            competing_lock = original_acquire(target_layout, hooks)
            try:
                downloader_install._run_shared_install_transaction(
                    layout=target_layout,
                    prepared=competing,
                    transaction_id="ffeeddccbbaa9988",
                    hooks=_HooksRecorder().hooks(),
                )
            finally:
                competing_lock.release()
        return original_acquire(target_layout, hooks)

    monkeypatch.setattr(downloader_install, "_acquire_install_lock", acquire_after_competing_install)
    run_install_stage(
        layout=layout,
        prepared=candidate,
        transaction_id="0123456789abcdef",
        hooks=recorder.hooks(),
    )

    assert recorder.installed == 1
    assert recorder.commit_started == 0
    assert not candidate.staging_path.exists()
    assert public_runtime.read_current_pointer(layout).package_id == competing.package_id
    assert _single_version_id(layout) == competing.package_id


def test_install_stage_resumes_after_crash_between_marker_and_current(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    skip_codesign: None,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    prepared = _prepared(layout, tmp_path, job_id="0123456789abcdef")

    original_write_current = public_install.write_current_pointer

    def fail_first_current(target_layout: public_runtime.PublicRuntimePackageLayout, package_id: str) -> None:
        original_write_current(target_layout, package_id)
        raise OSError("injected current fsync failure")

    monkeypatch.setattr(public_install, "write_current_pointer", fail_first_current)
    with pytest.raises(PackageError, match="fsync"):
        run_install_stage(
            layout=layout, prepared=prepared, transaction_id="0123456789abcdef", hooks=_HooksRecorder().hooks()
        )

    pending = read_install_pending_marker(layout)
    assert pending is not None
    assert pending.phase == "publishing"

    monkeypatch.setattr(public_install, "write_current_pointer", original_write_current)
    run_install_stage(
        layout=layout, prepared=prepared, transaction_id="0123456789abcdef", hooks=_HooksRecorder().hooks()
    )

    assert read_install_pending_marker(layout) is None
    assert public_runtime.read_current_pointer(layout).package_id == prepared.package_id
    assert _single_version_id(layout) == prepared.package_id


@pytest.mark.skipif(sys.platform != "darwin", reason="codesign is available only on macOS")
def test_install_stage_rejects_unsigned_macos_runtime(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.runtime_downloader.install import _verify_macos_codesign

    layout = _layout(monkeypatch, tmp_path)
    prepared = _prepared(layout, tmp_path, job_id="0123456789abcdef", sign=False)

    with pytest.raises(PackageError) as excinfo:
        run_install_stage(
            layout=layout, prepared=prepared, transaction_id="0123456789abcdef", hooks=_HooksRecorder().hooks()
        )

    assert excinfo.value.code is model.ErrorCode.INSTALL
    assert "codesign" in str(excinfo.value)

    with pytest.raises(Exception, match="codesign"):
        _verify_macos_codesign(prepared.staging_path / _MACOS_TOP_ROOT)


def test_verify_macos_codesign_requires_nexus_proof_even_for_a_signed_bundle(tmp_path: Path) -> None:
    from nexus_web.runtime_downloader.install import _verify_macos_codesign

    candidates = (
        Path("/System/Applications/Calculator.app"),
        Path("/Applications/Calculator.app"),
    )
    system_app = next((path for path in candidates if path.is_dir()), None)
    if system_app is None:
        pytest.skip("no signed system app available for the positive codesign check")
    subprocess.run(("/usr/bin/codesign", "--verify", "--deep", "--strict", str(system_app)), check=True)
    with pytest.raises(PublicRuntimeInstallError, match="Cannot read macOS build proof"):
        _verify_macos_codesign(system_app)


def test_worker_rejects_request_id_that_does_not_match_job_directory(tmp_path: Path) -> None:
    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1000,
        source=JobSource.LOCAL,
        identity=_windows_identity(),
        manifest_url=None,
        local_zip_path=str(tmp_path / "runtime.zip"),
        supersedes_job_id=None,
    )
    different_job_id = model.generate_job_id()
    paths = model.job_paths_for(tmp_path / "jobs", different_job_id)
    model.write_job_request(paths.request_path, request)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.NONE))

    assert worker.run_worker(paths.job_dir, os.getpid()) == 3
    assert not paths.state_path.exists()


def test_worker_full_local_chain_installs_and_reports_waiting_start(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    zip_path = _windows_zip(tmp_path)
    monkeypatch.setenv("NEXUS_WEB_UI_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1000,
        source=JobSource.LOCAL,
        identity=_windows_identity(),
        manifest_url=None,
        local_zip_path=str(zip_path),
        supersedes_job_id=None,
    )
    paths = _write_job(tmp_path / "jobs", request)
    layout = public_install.public_runtime_layout("windows", "x64")
    env = dict(os.environ)

    first = subprocess.Popen(
        (sys.executable, str(Path(worker.__file__).resolve()), str(paths.job_dir), str(os.getpid())),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )
    try:
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if paths.state_path.exists():
                try:
                    state = model.read_job_state(paths.state_path)
                except model.JobFileError:
                    time.sleep(0.05)
                    continue
                if state.status is model.TaskStatus.WAITING and state.stage is model.WorkStage.NONE:
                    break
            if first.poll() is not None:
                raise AssertionError(f"worker exited early: {first.communicate()[1]}")
            time.sleep(0.05)
        else:
            raise AssertionError("worker never reached the prepared waiting state")
        model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.INSTALL_ALLOWED))
        _, stderr = first.communicate(timeout=60)
        assert first.returncode == 0, stderr
    finally:
        if first.poll() is None:
            first.kill()

    final = model.read_job_state(paths.state_path)
    assert final.status is model.TaskStatus.WAITING
    assert final.stage is model.WorkStage.START
    assert final.commit_started is True
    current = public_runtime.read_current_pointer(layout)
    assert current.package_id.startswith("nexus-web-ui-runtime-windows-x64-0.1.0-")
    assert _single_version_id(layout) == current.package_id
    assert read_install_pending_marker(layout) is None
    prepared = read_prepared_package(paths.prepared_path)
    assert prepared.package_id == current.package_id


def _snapshot_state(
    tmp_path: Path,
    job_id: str,
    *,
    status: model.TaskStatus,
    stage: model.WorkStage,
    commit_started: bool = False,
    sequence: int = 1,
    error_code: model.ErrorCode | None = None,
) -> None:
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    state = model.JobState(
        sequence=sequence,
        status=status,
        stage=stage,
        source=JobSource.ONLINE,
        artifact_id="a",
        artifact_url="https://example.test/x.zip",
        local_zip_path=None,
        downloaded_bytes=1,
        total_bytes=1,
        speed_bytes_per_second=0.0,
        prepared_dir=str(tmp_path / "staging") if stage is not model.WorkStage.NONE else None,
        commit_started=commit_started,
        error_code=error_code,
        error_message=error_code.value if error_code is not None else None,
    )
    model.write_job_state(paths.state_path, state, durable=True)


def test_allow_install_gate_decisions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    launcher = _RecordingLauncher()
    services = _FakeServices()
    controller = _controller(tmp_path, launcher, services)
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")

    assert controller.allow_install_when_ready(job_id) is InstallGate.WORKER_NOT_READY

    _snapshot_state(tmp_path, job_id, status=model.TaskStatus.WAITING, stage=model.WorkStage.NONE)
    controller._jobs.start(job_id)

    services.runtime_available = True
    assert controller.allow_install_when_ready(job_id) is InstallGate.ALLOWED
    assert services.stopped_helper == 0
    assert (
        model.read_job_control(model.job_paths_for(tmp_path / "jobs", job_id).control_path).command
        is model.ControlCommand.INSTALL_ALLOWED
    )

    services.runtime_available = False
    services.sessions_active = True
    model.write_job_control(
        model.job_paths_for(tmp_path / "jobs", job_id).control_path, model.JobControl(model.ControlCommand.NONE)
    )
    assert controller.allow_install_when_ready(job_id) is InstallGate.WAITING_FOR_SESSIONS
    assert controller.waiting_for_runtime_release(job_id) is True
    assert (
        model.read_job_control(model.job_paths_for(tmp_path / "jobs", job_id).control_path).command
        is model.ControlCommand.NONE
    )

    services.sessions_active = False
    assert controller.allow_install_when_ready(job_id) is InstallGate.ALLOWED
    assert controller.waiting_for_runtime_release(job_id) is False
    assert services.stopped_helper == 1
    assert services.stopped_broker == 1
    assert (
        model.read_job_control(model.job_paths_for(tmp_path / "jobs", job_id).control_path).command
        is model.ControlCommand.INSTALL_ALLOWED
    )


def test_waiting_coordinator_releases_only_its_idle_helper(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    services = _FakeServices()
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    job = controller._jobs.create(source=JobSource.ONLINE, manifest_url="https://example.test/m.json")
    _snapshot_state(tmp_path, job, status=model.TaskStatus.WAITING, stage=model.WorkStage.NONE)
    controller._jobs.start(job)

    def already_owned(_job_id: str | None) -> bool:
        return False

    monkeypatch.setattr(controller._install_orchestrator, "claim_transaction", already_owned)

    services.sessions_active = True
    assert controller.allow_install_when_ready(job) is InstallGate.WAITING_FOR_USAGE
    assert services.stopped_helper == 0
    services.sessions_active = False
    assert controller.allow_install_when_ready(job) is InstallGate.WAITING_FOR_USAGE
    assert services.stopped_helper == 1 and services.stopped_broker == 0
    assert (
        model.read_job_control(model.job_paths_for(tmp_path / "jobs", job).control_path).command
        is model.ControlCommand.NONE
    )


def test_allow_install_restores_broker_when_stop_fails(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    launcher = _RecordingLauncher()
    services = _FakeServices()
    services.stop_broker_ok = False
    controller = _controller(tmp_path, launcher, services)
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    _snapshot_state(tmp_path, job_id, status=model.TaskStatus.WAITING, stage=model.WorkStage.NONE)
    controller._jobs.start(job_id)

    with pytest.raises(DownloaderError, match="frame broker"):
        controller.allow_install_when_ready(job_id)

    assert services.activated_broker == 1
    assert (
        model.read_job_control(model.job_paths_for(tmp_path / "jobs", job_id).control_path).command
        is model.ControlCommand.NONE
    )


@pytest.mark.parametrize("confirm_start", (False, True))
def test_finalize_service_start_success_and_retry(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    confirm_start: bool,
) -> None:
    from nexus_web.cef import process_control

    layout = _layout(monkeypatch, tmp_path)
    package_id = "nexus-web-ui-runtime-macos-arm64-current"
    layout.package_root(package_id).mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)
    executable = str(layout.package_root(package_id) / "Contents/MacOS/NexusWebUIRuntime")
    Path(executable).parent.mkdir(parents=True)
    Path(executable).touch()

    def actual_process(_pid: int) -> str:
        return executable

    monkeypatch.setattr(process_control, "macos_process_executable", actual_process)
    launcher = _RecordingLauncher()
    services = _FakeServices()
    services.helper_executable = executable
    controller = _controller(tmp_path, launcher, services)
    job_id = controller._jobs.create(
        source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json", confirm_start=confirm_start
    )
    controller._adopt_job(job_id)
    handle = launcher.handle
    controller._jobs.start(job_id)
    _snapshot_state(
        tmp_path,
        job_id,
        status=model.TaskStatus.WAITING,
        stage=model.WorkStage.START,
        commit_started=not confirm_start,
    )
    controller.notify_client_bound()
    assert controller.panel_state() is not None
    assert isinstance(handle, _FakeHandle)
    handle.exit_code = 0

    services.start_helper_ok = False
    assert controller.finalize_service_start(job_id) is False
    snapshot = controller._job_snapshot(job_id)
    assert snapshot.status is model.TaskStatus.ERROR
    assert snapshot.error_code is model.ErrorCode.START
    assert model.job_paths_for(tmp_path / "jobs", job_id).job_dir.is_dir()

    services.start_helper_ok = True
    if confirm_start:
        assert controller.finalize_service_start(job_id) is False
    assert controller.finalize_service_start(job_id) is True
    assert services.invalidated == 2
    assert services.activated_broker == 2
    assert services.started_helper == 2
    assert len(launcher.launches) == 1
    assert not model.job_paths_for(tmp_path / "jobs", job_id).job_dir.exists()
    assert controller._job_snapshot(job_id).status is model.TaskStatus.DONE
    assert controller.active_job_id is None
    assert controller.panel_state() is None
    services.blocker_codes = ()
    assert controller.notify_client_bound() is False
    assert controller.panel_state() is None


@pytest.mark.parametrize("interruption", ("committed", "pending"))
def test_mac_repair_does_not_complete_an_unmatched_installation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, interruption: str
) -> None:
    from nexus_web.cef import process_control
    from nexus_web.runtime.availability.package.install_model import InstallPendingMarker, write_install_pending_marker

    layout = _layout(monkeypatch, tmp_path)
    package_id = "nexus-web-ui-runtime-macos-arm64-current"
    layout.package_root(package_id).mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)
    services = _FakeServices()
    executable = str(layout.package_root(package_id) / "Contents/MacOS/NexusWebUIRuntime")
    Path(executable).parent.mkdir(parents=True)
    Path(executable).touch()
    services.helper_executable = executable

    def actual_process(_pid: int) -> str:
        return executable

    monkeypatch.setattr(process_control, "macos_process_executable", actual_process)
    controller = _controller(tmp_path, _RecordingLauncher(), services)
    job = controller._jobs.create(
        source=JobSource.ONLINE, manifest_url="https://example.test/m.json", confirm_start=True
    )
    controller._adopt_job(job)
    _snapshot_state(
        tmp_path,
        job,
        status=model.TaskStatus.WAITING,
        stage=model.WorkStage.START,
        commit_started=interruption == "committed",
    )
    if interruption == "pending":
        write_install_pending_marker(layout, InstallPendingMarker(job, None, package_id, "cleanup"))
    request = controller._jobs.read_request(job)
    pending = read_install_pending_marker(layout)

    assert not controller.finalize_service_start(job)
    assert not controller.finalize_service_start(job)
    assert controller.active_job_id == job
    assert controller._job_snapshot(job).error_code is model.ErrorCode.START
    assert controller._jobs.read_request(job) == request
    assert public_runtime.read_current_pointer(layout).package_id == package_id
    assert read_install_pending_marker(layout) == pending


def test_windows_started_helper_must_match_current_runtime_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path / "home")
    layout = public_install.public_runtime_layout("windows", "x64")
    package_id = "nexus-web-ui-runtime-windows-x64-test"
    package_root = layout.package_root(package_id)
    package_root.mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)
    services = _FakeServices()
    services.helper_executable = str(package_root / "NexusWebUIRuntime.exe")
    controller = _controller(
        tmp_path,
        _RecordingLauncher(),
        services,
        identity=_windows_identity(),
    )
    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1000,
        source=JobSource.LOCAL,
        identity=_windows_identity(),
        manifest_url=None,
        local_zip_path=str(tmp_path / "runtime.zip"),
        supersedes_job_id=None,
    )

    from nexus_web.cef import windows_lifecycle

    expected_image = package_root / "NexusWebUIRuntime.exe"
    expected_image.touch()
    image = tmp_path / "wrong.exe"

    def process_image(pid: int) -> str:
        assert pid == services.helper_pid
        return str(image)

    monkeypatch.setattr(windows_lifecycle, "windows_process_executable", process_image)
    assert not controller._install_orchestrator._started_helper_matches_current(
        request, services.helper_process_identity()
    )
    image = expected_image
    assert controller._install_orchestrator._started_helper_matches_current(request, services.helper_process_identity())

    services.helper_executable = str(tmp_path / "old" / "NexusWebUIRuntime.exe")
    assert not controller._install_orchestrator._started_helper_matches_current(
        request, services.helper_process_identity()
    )
    services.helper_executable = str(package_root / "NexusWebUIRuntime.exe")
    services.helper_pid = None
    assert not controller._install_orchestrator._started_helper_matches_current(
        request, services.helper_process_identity()
    )


def test_reconcile_worker_exit_restores_broker_only_before_commit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    launcher = _RecordingLauncher()
    services = _FakeServices()
    controller = _controller(tmp_path, launcher, services)
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    _snapshot_state(tmp_path, job_id, status=model.TaskStatus.WAITING, stage=model.WorkStage.NONE)
    controller._jobs.start(job_id)
    assert controller.allow_install_when_ready(job_id) is InstallGate.ALLOWED
    handle = launcher.handle
    assert isinstance(handle, _FakeHandle)
    handle.exit_code = 0

    controller.reconcile_worker_exit(job_id)
    assert services.activated_broker == 1

    services.activated_broker = 0
    controller2_job = job_id
    _snapshot_state(
        tmp_path, controller2_job, status=model.TaskStatus.WAITING, stage=model.WorkStage.START, commit_started=True
    )
    controller.reconcile_worker_exit(controller2_job)
    assert services.activated_broker == 0


def test_superseding_precommit_job_restores_broker_and_clears_install_state(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    services = _FakeServices()
    controller = _controller(tmp_path, launcher, services)
    old_job_id = controller._jobs.create(
        source=model.JobSource.ONLINE,
        manifest_url="https://example.test/m.json",
    )
    controller._adopt_job(old_job_id)
    old_paths = model.job_paths_for(tmp_path / "jobs", old_job_id)
    _snapshot_state(tmp_path, old_job_id, status=model.TaskStatus.WAITING, stage=model.WorkStage.NONE)
    controller._jobs.start(old_job_id)
    assert controller.allow_install_when_ready(old_job_id) is InstallGate.ALLOWED
    controller._install_orchestrator._service_failures[old_job_id] = "stale service failure"
    launcher.handle.exit_code = 0
    launcher.handle = _FakeHandle()

    assert controller.request_local_install(tmp_path / "runtime.zip") is None

    new_job_id = controller.active_job_id
    assert new_job_id is not None and new_job_id != old_job_id
    assert not old_paths.job_dir.exists()
    new_request = model.read_job_request(model.job_paths_for(tmp_path / "jobs", new_job_id).request_path)
    assert new_request.supersedes_job_id == old_job_id
    assert services.activated_broker == 1
    assert controller._install_orchestrator.service_failure(old_job_id) is None
    assert old_job_id not in controller._install_orchestrator._install_gates
    assert old_job_id not in controller._install_orchestrator._broker_stop_ledger


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize(
    "stage,error",
    [
        (model.WorkStage.FETCH, model.ErrorCode.OFFLINE),
        (model.WorkStage.FETCH, model.ErrorCode.NO_PACKAGE),
        (model.WorkStage.DOWNLOAD, model.ErrorCode.NETWORK),
        (model.WorkStage.FETCH, model.ErrorCode.INVALID_MANIFEST),
        (model.WorkStage.FETCH, model.ErrorCode.INCOMPATIBLE),
        (model.WorkStage.INSTALL, model.ErrorCode.INCOMPATIBLE),
        (model.WorkStage.START, model.ErrorCode.INCOMPATIBLE),
    ],
)
def test_repair_retry_requires_reselection_only_when_source_changes(
    tmp_path: Path, stage: model.WorkStage, error: model.ErrorCode, changed: bool
) -> None:
    from nexus_web.runtime_downloader.selection import remember_selection
    from nexus_web.runtime_downloader.transfer import runtime_artifact_target
    from qa.tests.runtime.runtime_downloader._transfer_fixtures import _artifact

    launcher = _RecordingLauncher()
    services = _FakeServices()
    controller = _controller(tmp_path, launcher, services)
    job = controller._jobs.create(source=JobSource.ONLINE, manifest_url=services.manifest)
    controller._adopt_job(job)
    paths = model.job_paths_for(tmp_path / "jobs", job)
    remember_selection(controller._jobs.read_request(job), paths, runtime_artifact_target(_artifact()))
    selected = (paths.job_dir / "selection.json").read_bytes()
    _snapshot_state(tmp_path, job, status=model.TaskStatus.ERROR, stage=stage, error_code=error)
    if changed:
        services.manifest = "https://replacement.test/manifest.json"
        controller._panel_session._activate("retry_action")
        assert controller.active_job_id is None and not launcher.launches
        assert controller.prompt_error and controller.prompt_error[0] is model.ErrorCode.TARGET_CHANGED
        controller._panel_session._activate("retry_action")
        new_job = controller.active_job_id
        assert new_job is not None and new_job != job
        assert controller._jobs.read_request(new_job).manifest_url == services.manifest
        return
    assert controller._retry_active_job()
    assert controller.active_job_id == job and len(launcher.launches) == 1
    assert (paths.job_dir / "selection.json").read_bytes() == selected


@pytest.mark.parametrize("commit_started,confirm_start", [(False, False), (True, False), (False, True)])
def test_cli_confirmation_preserves_original_repair_ownership(
    tmp_path: Path, commit_started: bool, confirm_start: bool
) -> None:
    jobs = _controller(tmp_path, _RecordingLauncher())._jobs
    owner = SystemFileLock(tmp_path / "transaction.lock")
    source = "https://example.test/manifest.json"
    job = jobs.create(source=JobSource.ONLINE, manifest_url=source, confirm_start=confirm_start)
    _snapshot_state(
        tmp_path,
        job,
        status=model.TaskStatus.ERROR,
        stage=model.WorkStage.INSTALL,
        error_code=model.ErrorCode.INSTALL,
        commit_started=commit_started,
    )
    if confirm_start:
        with pytest.raises(JobBusyError):
            jobs.confirm_repair(source=JobSource.ONLINE, manifest_url=source, local_zip_path=None, owner=owner)
    else:
        assert (
            jobs.confirm_repair(source=JobSource.ONLINE, manifest_url=source, local_zip_path=None, owner=owner) == job
        )
    if confirm_start or commit_started:
        with pytest.raises(JobBusyError):
            jobs.confirm_repair(
                source=JobSource.LOCAL, manifest_url=None, local_zip_path=tmp_path / "new.zip", owner=owner
            )
    assert jobs.read_request(job).manifest_url == source


def test_retry_does_not_abandon_worker_that_has_not_exited(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    services = _FakeServices()
    controller = _controller(tmp_path, launcher, services)
    job_id = controller._jobs.create(
        source=model.JobSource.ONLINE,
        manifest_url="https://example.test/m.json",
    )
    controller._adopt_job(job_id)
    _snapshot_state(tmp_path, job_id, status=model.TaskStatus.WAITING, stage=model.WorkStage.NONE)
    controller._jobs.start(job_id)
    assert controller.allow_install_when_ready(job_id) is InstallGate.ALLOWED
    _snapshot_state(
        tmp_path,
        job_id,
        status=model.TaskStatus.ERROR,
        stage=model.WorkStage.DOWNLOAD,
        sequence=2,
        error_code=model.ErrorCode.NETWORK,
    )

    assert controller._retry_active_job() is True
    assert controller.prompt_error is not None and controller.prompt_error[0] is model.ErrorCode.IN_USE
    assert len(launcher.launches) == 1
    assert services.activated_broker == 0

    launcher.handle.exit_code = 0
    controller.reconcile_worker_exit(job_id)
    assert services.activated_broker == 1


def test_force_stop_requires_uncommitted_state_and_free_install_lock(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    launcher = _RecordingLauncher()
    services = _FakeServices()
    controller = _controller(tmp_path, launcher, services)
    job_id = controller._jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    _snapshot_state(tmp_path, job_id, status=model.TaskStatus.RUNNING, stage=model.WorkStage.DOWNLOAD)
    handle = launcher.handle
    controller._jobs.start(job_id)
    assert isinstance(handle, _FakeHandle)

    assert controller._jobs.force_stop(job_id) is True
    assert handle.killed is True

    handle2 = _FakeHandle(exit_code=None)
    launcher.handle = handle2
    controller._jobs.start(job_id)
    _snapshot_state(
        tmp_path, job_id, status=model.TaskStatus.RUNNING, stage=model.WorkStage.INSTALL, commit_started=True
    )
    assert controller._jobs.force_stop(job_id) is False
    assert handle2.killed is False

    _snapshot_state(
        tmp_path, job_id, status=model.TaskStatus.RUNNING, stage=model.WorkStage.INSTALL, commit_started=False
    )
    layout = public_install.public_runtime_layout("macos", "arm64")
    layout.lock_path.parent.mkdir(parents=True, exist_ok=True)
    with SystemFileLock(layout.lock_path):
        assert controller._jobs.force_stop(job_id) is False
    assert handle2.killed is False

    handle2.exit_code = 0
    worker_lock = SystemFileLock(model.job_paths_for(tmp_path / "jobs", job_id).worker_lock_path)
    with worker_lock:
        assert controller._jobs.force_stop(job_id) is False
    assert handle2.killed is False

    controller_without_handle = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    controller_without_handle._adopt_job(job_id)
    with worker_lock:
        assert controller_without_handle._jobs.force_stop(job_id) is False


def test_published_transaction_recovers_offline_after_original_zip_is_removed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, skip_codesign: None
) -> None:
    from nexus_web.runtime.availability.package import versions
    from nexus_web.runtime_downloader.prepared_package import write_prepared_package
    from nexus_web.runtime_downloader.transfer import source_key_for_manifest_url
    from qa.tests.runtime._runtime_fixtures import _artifact_for

    layout = _layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path / "original")
    manifest_url = "https://packages.test/manifest.json"
    job_id = "1234567890abcdef"
    request = model.JobRequest(job_id, 1000, JobSource.ONLINE, _identity(), manifest_url, None, None)
    paths = _write_job(tmp_path / "jobs", request)
    artifact = _artifact_for(zip_path)
    prepared = prepare_runtime_package(
        zip_path=zip_path,
        source=JobSource.ONLINE,
        layout=layout,
        job_id=job_id,
        identity=_identity(),
        artifact=PackageArtifactInput(
            online_artifact=artifact,
            zip_sha256=artifact.sha256,
            manifest_source_key=source_key_for_manifest_url(manifest_url),
        ),
        hooks=PackageHooks(check_control=lambda stage: None, report_stage=lambda stage: None),
    )
    write_prepared_package(paths.prepared_path, prepared)
    original_cleanup = versions._remove_runtime_version_directories

    def interrupted(_entries: tuple[Path, ...], *, require_legacy_idle: bool) -> tuple[str, ...]:
        raise PublicRuntimeInstallError("cleanup interrupted")

    monkeypatch.setattr(versions, "_remove_runtime_version_directories", interrupted)
    with pytest.raises(PackageError, match="cleanup interrupted"):
        run_install_stage(layout=layout, prepared=prepared, transaction_id=job_id, hooks=_HooksRecorder().hooks())
    assert read_install_pending_marker(layout) is not None
    assert not prepared.staging_path.exists()
    published_origin = (layout.version_dir(prepared.package_id) / "origin.json").read_bytes()
    zip_path.unlink()
    monkeypatch.setattr(versions, "_remove_runtime_version_directories", original_cleanup)

    def no_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("published recovery must not fetch or extract another package")

    monkeypatch.setattr(worker, "_fetch_and_download", no_network)
    monkeypatch.setattr(worker, "prepare_runtime_package", no_network)

    def allow_install(**_kwargs: object) -> None:
        return None

    monkeypatch.setattr(worker, "wait_for_install_allowed", allow_install)
    assert worker.run_worker(paths.job_dir, os.getpid(), allow_network=False) == 0
    state = model.read_job_state(paths.state_path)
    assert state.stage is model.WorkStage.START and state.error_code is None
    assert read_install_pending_marker(layout) is None
    assert public_runtime.read_current_pointer(layout).package_id == prepared.package_id
    assert (layout.version_dir(prepared.package_id) / "origin.json").read_bytes() == published_origin
    assert not prepared.staging_path.exists()


def test_recovery_checks_worker_liveness_before_shared_transaction(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    job = controller._jobs.create(source=JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip")
    paths = model.job_paths_for(tmp_path / "jobs", job)
    calls: list[None] = []
    monkeypatch.setattr(controller._install_orchestrator, "recover_pending_update", lambda: calls.append(None))
    with SystemFileLock(paths.worker_lock_path):
        controller.prepare_recovery()
        controller.pump()
        assert calls == []
    controller.pump()
    assert calls == [None]


@dataclass(frozen=True)
class _WindowsUpdate:
    layout: public_runtime.PublicRuntimePackageLayout
    paths: model.JobPaths
    prepared: PreparedRuntimePackage
    target: model.RuntimeArtifactTarget

    @property
    def job_id(self) -> str:
        return self.paths.job_dir.name

    def run(self) -> model.JobState:
        assert worker.run_worker(self.paths.job_dir, os.getpid(), allow_network=False) == 0
        return model.read_job_state(self.paths.state_path)


@pytest.fixture
def windows_update(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _WindowsUpdate:
    from nexus_web.runtime_downloader.transfer import runtime_artifact_target, source_key_for_manifest_url
    from nexus_web.runtime_downloader.update_model import identity_payload
    from qa.tests.runtime._runtime_fixtures import _artifact_for, _write_windows_runtime

    _layout(monkeypatch, tmp_path)
    identity = _windows_identity()
    layout = public_install.public_runtime_layout(identity.platform, identity.arch)
    old_id = "nexus-web-ui-runtime-windows-x64-old"
    _write_windows_runtime(layout.package_root(old_id))
    public_runtime.write_ready_sentinel(layout, old_id)
    public_runtime.write_current_pointer(layout, old_id)
    archive = _windows_zip(tmp_path / "update", nexus_web_ui_version="0.1.1")
    artifact = replace(
        _artifact_for(archive, nexus_web_ui_version="0.1.1"), artifact_id="windows-update", **identity_payload(identity)
    )
    job_id = "1111111111111111"
    url = "https://packages.test/windows.json"
    target = runtime_artifact_target(artifact)
    request = model.JobRequest(
        job_id=job_id,
        created_at_unix_ms=1,
        source=JobSource.ONLINE,
        identity=identity,
        manifest_url=url,
        local_zip_path=None,
        supersedes_job_id=None,
        purpose=model.JobPurpose.COMPATIBLE_UPDATE,
        target=target,
    )
    paths = _write_job(tmp_path / "jobs", request)
    prepared = prepare_runtime_package(
        zip_path=archive,
        source=JobSource.ONLINE,
        layout=layout,
        job_id=job_id,
        identity=identity,
        artifact=PackageArtifactInput(
            online_artifact=artifact, zip_sha256=artifact.sha256, manifest_source_key=source_key_for_manifest_url(url)
        ),
        hooks=PackageHooks(check_control=lambda _stage: None, report_stage=lambda _stage: None),
    )
    write_prepared_package(paths.prepared_path, prepared)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.INSTALL_ALLOWED))
    return _WindowsUpdate(layout, paths, prepared, target)


class _InterruptedUpdate(BaseException):
    pass


@pytest.mark.parametrize("stop", ("before_record", "after_record", "before_stash", "after_stash"))
def test_windows_interruption_at_start_of_switch(
    windows_update: _WindowsUpdate, monkeypatch: pytest.MonkeyPatch, stop: str
) -> None:
    from nexus_web.runtime_downloader import compatible_update as updates

    job = windows_update
    root = updates.rollback_transaction_path(job.layout, job.job_id)
    pointer = job.layout.current_pointer_path.read_bytes()
    old_id = public_runtime.read_current_pointer(job.layout).package_id
    write_marker = updates._write_marker
    stash = updates._stash_old_version

    def interrupt_record(
        layout: public_runtime.PublicRuntimePackageLayout, marker: updates.CompatibleUpdateMarker
    ) -> None:
        if stop == "after_record":
            write_marker(layout, marker)
        raise _InterruptedUpdate()

    def interrupt_stash(
        layout: public_runtime.PublicRuntimePackageLayout, marker: updates.CompatibleUpdateMarker
    ) -> None:
        if stop == "after_stash":
            stash(layout, marker)
        raise _InterruptedUpdate()

    with monkeypatch.context() as patch:
        if stop in {"before_record", "after_record"}:
            patch.setattr(updates, "_write_marker", interrupt_record)
        else:
            patch.setattr(updates, "_stash_old_version", interrupt_stash)
        with pytest.raises(_InterruptedUpdate):
            job.run()
    assert root.exists() == (stop in {"before_stash", "after_stash"})
    assert job.layout.current_pointer_path.read_bytes() == pointer
    recovery = updates.recover_pending_compatible_update(job.layout)
    assert recovery is (
        updates.CompatibleUpdateRecovery.NONE
        if stop == "before_record"
        else updates.CompatibleUpdateRecovery.ROLLED_BACK
    )
    assert _single_version_id(job.layout) == old_id
    assert public_runtime.resolve_current_runtime_package(job.layout).status.value == "available"
    assert not root.exists() and not updates.compatible_update_pending(job.layout)
    assert not job.layout.install_pending_path.exists()
    assert job.layout.current_pointer_path.read_bytes() == pointer
    assert job.prepared.staging_path.is_dir()
    assert job.run().stage is model.WorkStage.START
    assert updates.confirm_compatible_update(job.layout, transaction_id=job.job_id, expected_target=job.target)
    assert _single_version_id(job.layout) == job.prepared.package_id


@pytest.mark.parametrize("residue", ("empty", "file", "subdirectory", "not_directory"))
def test_windows_update_retries_interrupted_rollback_setup(windows_update: _WindowsUpdate, residue: str) -> None:
    from nexus_web.runtime_downloader import compatible_update as updates

    job = windows_update
    root = updates.rollback_transaction_path(job.layout, job.job_id)
    root.mkdir(parents=True)  # Earlier builds created this before recording the switch.
    other = updates.rollback_transaction_path(job.layout, "2222222222222222")
    other.mkdir()
    if residue != "empty":
        pointer = job.layout.current_pointer_path.read_bytes()
        if residue == "file":
            (root / "unknown").write_bytes(b"keep")
        elif residue == "subdirectory":
            (root / "unknown").mkdir()
        else:
            root.rmdir()
            root.write_bytes(b"keep")
        assert job.run().error_code is model.ErrorCode.INSTALL
        assert not updates.compatible_update_pending(job.layout) and not job.layout.install_pending_path.exists()
        assert job.layout.current_pointer_path.read_bytes() == pointer
        assert job.prepared.staging_path.is_dir()
        if residue == "file":
            assert (root / "unknown").read_bytes() == b"keep"
            (root / "unknown").unlink()
        elif residue == "subdirectory":
            (root / "unknown").rmdir()
        else:
            assert root.read_bytes() == b"keep"
            root.unlink()
    assert job.run().stage is model.WorkStage.START
    assert updates.confirm_compatible_update(job.layout, transaction_id=job.job_id, expected_target=job.target)
    assert _single_version_id(job.layout) == job.prepared.package_id
    assert not root.exists() and not job.prepared.staging_path.exists()
    assert list(other.iterdir()) == []


@pytest.mark.parametrize("evidence", ("matched", "missing", "nonempty"))
def test_discard_windows_update_retires_only_its_proven_empty_directory(
    windows_update: _WindowsUpdate, tmp_path: Path, evidence: str
) -> None:
    from nexus_web.runtime_downloader import compatible_update as updates

    job = windows_update
    root = updates.rollback_transaction_path(job.layout, job.job_id)
    root.mkdir(parents=True)
    other = updates.rollback_transaction_path(job.layout, "2222222222222222")
    other.mkdir()
    if evidence == "missing":
        job.paths.prepared_path.unlink()
    elif evidence == "nonempty":
        (root / "unrelated").write_bytes(b"keep")
    jobs = _controller(tmp_path, _RecordingLauncher(), identity=job.prepared.identity)._jobs
    pointer = job.layout.current_pointer_path.read_bytes()
    jobs.discard(job.job_id)
    assert root.exists() == (evidence != "matched")
    if evidence == "nonempty":
        assert (root / "unrelated").read_bytes() == b"keep"
    assert list(other.iterdir()) == []
    assert not job.prepared.staging_path.exists() and not job.paths.job_dir.exists()
    assert job.layout.current_pointer_path.read_bytes() == pointer


def test_windows_repair_keeps_existing_candidate_directory(windows_update: _WindowsUpdate) -> None:
    from qa.tests.runtime._runtime_fixtures import _write_windows_runtime

    job = windows_update
    candidate = job.prepared.package_id
    _write_windows_runtime(job.layout.package_root(candidate))
    public_runtime.write_ready_sentinel(job.layout, candidate)
    pointer = job.layout.current_pointer_path.read_bytes()
    ready = job.layout.ready_path(candidate).read_bytes()

    with pytest.raises(PackageError, match="already exists"):
        run_install_stage(
            layout=job.layout,
            prepared=job.prepared,
            transaction_id=job.job_id,
            confirm_start=True,
            hooks=_HooksRecorder().hooks(),
        )
    assert job.layout.ready_path(candidate).read_bytes() == ready
    assert job.layout.current_pointer_path.read_bytes() == pointer
    assert job.prepared.staging_path.is_dir()


def test_windows_update_refuses_another_jobs_staging(windows_update: _WindowsUpdate) -> None:
    from nexus_web.runtime_downloader import compatible_update as updates

    job = windows_update
    other = updates.rollback_transaction_path(job.layout, "2222222222222222")
    other.mkdir(parents=True)
    with pytest.raises(PackageError, match="does not belong"):
        run_install_stage(
            layout=job.layout,
            prepared=job.prepared,
            transaction_id=other.name,
            hooks=_HooksRecorder().hooks(),
            purpose=model.JobPurpose.COMPATIBLE_UPDATE,
            target=job.target,
        )
    assert list(other.iterdir()) == [] and job.prepared.staging_path.is_dir()
    assert not updates.compatible_update_pending(job.layout)


@pytest.mark.parametrize("unexpected", ("plain_file", "new-manifest"))
def test_windows_recovery_preserves_replaced_rollback_storage(
    windows_update: _WindowsUpdate, monkeypatch: pytest.MonkeyPatch, unexpected: str
) -> None:
    from nexus_web.runtime_downloader import compatible_update as updates

    job = windows_update

    def interrupt(_layout: public_runtime.PublicRuntimePackageLayout, _marker: updates.CompatibleUpdateMarker) -> None:
        raise _InterruptedUpdate()

    with monkeypatch.context() as patch:
        patch.setattr(updates, "_stash_old_version", interrupt)
        with pytest.raises(_InterruptedUpdate):
            job.run()
    root = updates.rollback_transaction_path(job.layout, job.job_id)
    root.mkdir(parents=True, exist_ok=True)
    if unexpected == "plain_file":
        root.rmdir()
        item = root
    else:
        item = root / unexpected
    item.write_bytes(b"unrelated")
    pointer = job.layout.current_pointer_path.read_bytes()
    marker = updates.read_compatible_update_marker(job.layout)
    with pytest.raises(PublicRuntimeInstallError):
        updates.recover_pending_compatible_update(job.layout)
    assert item.read_bytes() == b"unrelated" and job.prepared.staging_path.is_dir()
    assert job.layout.current_pointer_path.read_bytes() == pointer
    assert updates.read_compatible_update_marker(job.layout) == marker


def test_windows_confirmation_preserves_files_added_during_cleanup(
    windows_update: _WindowsUpdate, monkeypatch: pytest.MonkeyPatch
) -> None:
    from nexus_web.runtime_downloader import compatible_update as updates

    job = windows_update
    assert job.run().stage is model.WorkStage.START
    root = updates.rollback_transaction_path(job.layout, job.job_id)
    other = root / "unrelated"
    remove_old = updates.remove_owned_runtime_version

    def remove_with_arrival(layout: public_runtime.PublicRuntimePackageLayout, path: Path) -> None:
        remove_old(layout, path)
        other.write_bytes(b"keep")

    with monkeypatch.context() as patch:
        patch.setattr(updates, "remove_owned_runtime_version", remove_with_arrival)
        with pytest.raises(updates.ConfirmedUpdateCleanupError):
            updates.confirm_compatible_update(job.layout, transaction_id=job.job_id, expected_target=job.target)
    assert other.read_bytes() == b"keep"
    assert _single_version_id(job.layout) == job.prepared.package_id
    other.unlink()
    assert updates.recover_pending_compatible_update(job.layout) is updates.CompatibleUpdateRecovery.CONFIRMED
    assert not root.exists()


@pytest.mark.parametrize("failure", ("startup", "missing_confirmation"))
@pytest.mark.parametrize("commit_started", (False, True))
def test_windows_update_never_completes_the_old_target(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str, commit_started: bool
) -> None:
    layout = public_install.public_runtime_layout("windows", "x64")
    package_id = "nexus-web-ui-runtime-windows-x64-current"
    layout.package_root(package_id).mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, package_id)
    public_runtime.write_current_pointer(layout, package_id)
    identity = _windows_identity()
    target = model.RuntimeArtifactTarget(
        artifact_id="new-runtime",
        platform=identity.platform,
        arch=identity.arch,
        cef_version=identity.cef_version,
        chromium_version=identity.chromium_version,
        web_protocol=identity.web_protocol,
        bridge_abi=identity.bridge_abi,
        runtime_revision=2,
        nexus_web_ui_version="0.2.0",
        url="https://example.test/new.zip",
        size_bytes=1,
        unpacked_size_bytes=1,
        sha256="b" * 64,
    )
    services = _FakeServices()
    services.helper_executable = str(layout.package_root(package_id) / "NexusWebUIRuntime.exe")
    services.start_helper_ok = failure != "startup"
    launcher = _RecordingLauncher()
    controller = _controller(tmp_path, launcher, services, identity=identity)
    job_id = controller._jobs.create(
        source=model.JobSource.ONLINE,
        manifest_url="https://example.test/m.json",
        target=target,
    )
    controller._adopt_job(job_id)
    _snapshot_state(
        tmp_path,
        job_id,
        status=model.TaskStatus.WAITING,
        stage=model.WorkStage.START,
        commit_started=commit_started,
    )

    def restore_previous(_job_id: str) -> bool:
        return failure == "startup"

    monkeypatch.setattr(controller._install_orchestrator, "_restore_previous_runtime", restore_previous)
    assert controller.finalize_service_start(job_id) is False
    assert model.job_paths_for(tmp_path / "jobs", job_id).request_path.is_file()
    if failure == "startup":
        state = model.read_job_state(model.job_paths_for(tmp_path / "jobs", job_id).state_path)
        assert state.error_code is model.ErrorCode.INSTALL
        assert state.commit_started is False
        assert controller._retry_active_job() is True
        assert len(launcher.launches) == 1
        _snapshot_state(tmp_path, job_id, status=model.TaskStatus.WAITING, stage=model.WorkStage.NONE)
        controller._pump_active_job(job_id, controller._job_snapshot(job_id))
        control = model.read_job_control(model.job_paths_for(tmp_path / "jobs", job_id).control_path)
        assert control.command is model.ControlCommand.INSTALL_ALLOWED


def test_paused_download_does_not_hold_public_transaction(tmp_path: Path) -> None:
    from nexus_web.runtime.availability.package.ownership import runtime_transaction_lock

    controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    job = controller._jobs.create(source=JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip")
    _snapshot_state(tmp_path, job, status=model.TaskStatus.PAUSED, stage=model.WorkStage.DOWNLOAD)
    controller.reconcile_worker_exit(job)
    layout = public_install.public_runtime_layout("macos", "arm64")
    other = runtime_transaction_lock(layout)
    try:
        assert other.acquire(blocking=False)
    finally:
        other.release()
        controller._install_orchestrator.release_transaction()


@pytest.mark.parametrize(
    "phase",
    (
        "switched",
        "rolled_back",
        "rolled_back_same_archive",
        "confirmed",
        "cleaned",
        "warmed",
        "active_session",
        "other_user",
    ),
)
@pytest.mark.parametrize("platform_name", ("macos", "windows"))
def test_update_recovery_reconciles_the_persisted_job(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, phase: str, platform_name: str
) -> None:
    from nexus_web.runtime_downloader import compatible_update as updates
    from qa.tests.runtime._runtime_fixtures import _write_macos_app, _write_windows_runtime

    _layout(monkeypatch, tmp_path)
    identity = _identity() if platform_name == "macos" else _windows_identity()
    layout = public_install.public_runtime_layout(identity.platform, identity.arch)
    target = model.RuntimeArtifactTarget(
        artifact_id="new-runtime",
        platform=identity.platform,
        arch=identity.arch,
        cef_version=identity.cef_version,
        chromium_version=identity.chromium_version,
        web_protocol=identity.web_protocol,
        bridge_abi=identity.bridge_abi,
        runtime_revision=2,
        nexus_web_ui_version="0.2.0",
        url="https://example.test/new.zip",
        size_bytes=1,
        unpacked_size_bytes=1,
        sha256="b" * 64,
    )
    before = _controller(tmp_path, _RecordingLauncher(), identity=identity)
    job = before._jobs.create(
        source=JobSource.ONLINE,
        manifest_url="https://example.test/m.json",
        target=target,
    )
    original, candidate = (
        f"nexus-web-ui-runtime-{identity.platform}-{identity.arch}-{name}" for name in ("original", "candidate")
    )
    from nexus_web.runtime_downloader.prepared_package import write_prepared_package

    write_prepared_package(
        model.job_paths_for(tmp_path / "jobs", job).prepared_path,
        PreparedRuntimePackage(
            candidate,
            layout.staging_path(job),
            identity,
            "0.2.0",
            "0.2.0",
            1,
            target.sha256,
            JobSource.ONLINE,
            target.artifact_id,
            target.url,
            "test-source",
            target.runtime_revision,
        ),
    )
    for package in (original, candidate):
        if platform_name == "macos":
            _write_macos_app(layout.package_root(package))
        else:
            _write_windows_runtime(layout.package_root(package))
        public_runtime.write_ready_sentinel(layout, package)
    saved = updates.rollback_transaction_path(layout, job) / original
    saved.parent.mkdir(parents=True)
    layout.version_dir(original).rename(saved)
    public_runtime.write_current_pointer(layout, candidate)
    updates._write_marker(
        layout,
        updates.CompatibleUpdateMarker(job, original, candidate, "confirmed" if phase == "confirmed" else "switched"),
    )
    _snapshot_state(tmp_path, job, status=model.TaskStatus.WAITING, stage=model.WorkStage.START, commit_started=True)
    if phase in {"cleaned", "rolled_back_same_archive"}:
        from nexus_web.runtime.availability.package.origin import (
            RuntimeOriginArtifact,
            RuntimeOriginIdentity,
            RuntimeOriginSource,
            new_runtime_origin,
            write_runtime_origin,
        )

        if phase == "rolled_back_same_archive":
            assert updates.recover_pending_compatible_update(layout).value == "rolled_back"
        write_runtime_origin(
            layout,
            new_runtime_origin(
                package_id=original if phase == "rolled_back_same_archive" else candidate,
                identity=RuntimeOriginIdentity(
                    platform=identity.platform,
                    arch=identity.arch,
                    cef_version=identity.cef_version,
                    chromium_version=identity.chromium_version,
                    web_protocol=identity.web_protocol,
                    bridge_abi=identity.bridge_abi,
                ),
                source=RuntimeOriginSource.ONLINE_ZIP,
                artifact=RuntimeOriginArtifact(target.artifact_id, target.url, "test-source", target.sha256, 2),
            ),
        )
        if phase == "cleaned":
            assert updates.confirm_compatible_update(layout, transaction_id=job, expected_target=target)
    elif phase == "rolled_back":
        assert updates.recover_pending_compatible_update(layout).value == "rolled_back"

    launcher = _RecordingLauncher()
    services = _FakeServices()
    executable = "Contents/MacOS/NexusWebUIRuntime" if platform_name == "macos" else "NexusWebUIRuntime.exe"
    services.helper_executable = str(layout.package_root(candidate) / executable)
    if phase == "warmed":
        from nexus_web.runtime.availability.package.usage import acquire_runtime_package_usage

        lease = acquire_runtime_package_usage(
            layout=layout,
            package_root=layout.package_root(candidate),
            lease_token="warmup",
            blender_pid=os.getpid(),
            process_token=None,
            runtime_id="warmup",
        )
        assert lease is not None
        monkeypatch.setattr(services, "stop_helper", lease.release)
    restarted = _controller(tmp_path, launcher, services, identity=identity)
    restarted.prepare_recovery()
    if phase in {"active_session", "other_user"}:
        services.sessions_active = phase == "active_session"
        services.runtime_in_use = phase == "other_user"
        restarted.pump()
        assert restarted.active_job_id is None and restarted._recovery.has_work
        assert updates.compatible_update_pending(layout)
        assert public_runtime.read_current_pointer(layout).package_id == candidate
        assert services.stopped_helper == (0 if phase == "active_session" else 1)
        services.sessions_active = services.runtime_in_use = False
    restarted.pump()
    if phase in {"confirmed", "cleaned"}:
        assert restarted.active_job_id is None
        assert restarted._jobs.snapshot(job).status is model.TaskStatus.DONE
        assert public_runtime.read_current_pointer(layout).package_id == candidate
        restarted.pump()
        assert not restarted._recovery.has_work
        assert not launcher.launches
    else:
        assert restarted.active_job_id == job
        snapshot = restarted._job_snapshot(job)
        assert snapshot.error_code is model.ErrorCode.INSTALL and not snapshot.commit_started
        assert public_runtime.read_current_pointer(layout).package_id == original
        assert restarted._jobs.read_request(job).target == target
        assert restarted._retry_active_job()
        assert len(launcher.launches) == 1
    assert not services.reported_errors
    assert not updates.compatible_update_pending(layout)
    assert not (layout.root / "rollback").exists()


@pytest.mark.parametrize("interruption", ("cleaned", "origin_changed", "pending"))
def test_macos_local_recovery_after_confirmation_preserves_original_source(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, interruption: str
) -> None:
    from dataclasses import replace

    from nexus_web.cef import process_control
    from nexus_web.runtime.availability.package.install_model import InstallPendingMarker, write_install_pending_marker
    from nexus_web.runtime.availability.package.origin import read_runtime_origin, write_runtime_origin
    from nexus_web.runtime_downloader.prepared_package import write_prepared_package

    layout = _layout(monkeypatch, tmp_path)
    before = _controller(tmp_path, _RecordingLauncher(), identity=_identity())
    job = before._jobs.create(source=JobSource.LOCAL, local_zip_path=tmp_path / "removed.zip", confirm_start=True)
    prepared = _prepared(layout, tmp_path, job_id=job)
    paths = model.job_paths_for(tmp_path / "jobs", job)
    write_prepared_package(paths.prepared_path, prepared)
    hooks = downloader_install._public_install_hooks(layout=layout, prepared=prepared, hooks=_HooksRecorder().hooks())
    with SystemFileLock(layout.lock_path):
        public_install.publish_prepared_runtime_package(
            layout=layout,
            staging_path=prepared.staging_path,
            install_id=job,
            package_id=prepared.package_id,
            prepare_version_metadata=hooks.prepare_version_metadata,
        )
        public_runtime.write_current_pointer(layout, prepared.package_id)
    if interruption == "origin_changed":
        origin = read_runtime_origin(layout, prepared.package_id)
        write_runtime_origin(layout, replace(origin, zip_sha256="0" * 64))
    elif interruption == "pending":
        write_install_pending_marker(layout, InstallPendingMarker(job, None, prepared.package_id, "cleanup"))
    _snapshot_state(tmp_path, job, status=model.TaskStatus.WAITING, stage=model.WorkStage.START, commit_started=True)
    services = _FakeServices()
    services.helper_executable = str(layout.package_root(prepared.package_id) / "Contents/MacOS/NexusWebUIRuntime")

    def process_executable(_pid: int) -> str | None:
        return services.helper_executable

    monkeypatch.setattr(process_control, "macos_process_executable", process_executable)
    launcher = _RecordingLauncher()
    restarted = _controller(tmp_path, launcher, services, identity=_identity())
    restarted.prepare_recovery()
    restarted.pump()
    restarted.pump()
    assert not launcher.launches
    assert public_runtime.read_current_pointer(layout).package_id == prepared.package_id
    if interruption == "cleaned":
        assert restarted.active_job_id is None
        assert restarted._jobs.snapshot(job).status is model.TaskStatus.DONE
        assert services.started_helper == 0
    else:
        assert restarted.active_job_id == job
        assert restarted._job_snapshot(job).error_code is model.ErrorCode.INSTALL
        assert services.started_helper == 0
    assert not services.reported_errors


def test_recovery_install_keeps_the_in_use_error_category(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    layout = _layout(monkeypatch, tmp_path)
    prepared = _prepared(layout, tmp_path, job_id="5656565656565656")

    def occupied(**_kwargs: object) -> None:
        raise PublicRuntimeInstallError("runtime is in use", reason="in_use")

    monkeypatch.setattr(downloader_install, "install_public_runtime_package", occupied)
    with pytest.raises(PackageError) as failure:
        run_install_stage(
            layout=layout, prepared=prepared, transaction_id="5656565656565656", hooks=_HooksRecorder().hooks()
        )
    assert failure.value.code is model.ErrorCode.IN_USE
