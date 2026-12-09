from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from nexus_web.runtime.availability.package.metadata import CURRENT_WEB_PROTOCOL
from nexus_web.runtime_downloader import job_runtime, model, worker
from nexus_web.runtime_downloader.controller import (
    JobBusyError,
    JobNotFoundError,
)
from qa.tests.runtime._runtime_fixtures import (
    _job_manager,
    _RecordingLauncher,
)

_WORKER_PATH = Path(worker.__file__).resolve()


def _identity() -> model.RuntimeCompatibilityIdentity:
    return model.RuntimeCompatibilityIdentity(
        platform="macos",
        arch="arm64",
        cef_version="cef-1",
        chromium_version="chr-1",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=1,
    )


def _other_identity() -> model.RuntimeCompatibilityIdentity:
    return model.RuntimeCompatibilityIdentity(
        platform="windows",
        arch="x64",
        cef_version="cef-1",
        chromium_version="chr-1",
        web_protocol=CURRENT_WEB_PROTOCOL,
        bridge_abi=1,
    )


def _request(job_id: str, *, created: int = 1000, supersedes: str | None = None) -> model.JobRequest:
    return model.JobRequest(
        job_id=job_id,
        created_at_unix_ms=created,
        source=model.JobSource.ONLINE,
        identity=_identity(),
        manifest_url="https://example.test/manifest.json",
        local_zip_path=None,
        supersedes_job_id=supersedes,
    )


def _write_job_dir(jobs_root: Path, request: model.JobRequest) -> model.JobPaths:
    paths = model.job_paths_for(jobs_root, request.job_id)
    model.write_job_request(paths.request_path, request)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.NONE))
    return paths


def _state(
    sequence: int = 1,
    status: model.TaskStatus = model.TaskStatus.RUNNING,
    stage: model.WorkStage = model.WorkStage.DOWNLOAD,
    *,
    commit_started: bool = False,
) -> model.JobState:
    return model.JobState(
        sequence=sequence,
        status=status,
        stage=stage,
        source=model.JobSource.ONLINE,
        artifact_id="artifact-1",
        artifact_url="https://example.test/pkg.zip",
        local_zip_path=None,
        downloaded_bytes=10,
        total_bytes=100,
        speed_bytes_per_second=1.5,
        prepared_dir=None,
        commit_started=commit_started,
        error_code=None,
        error_message=None,
    )


def _dead_pid() -> int:
    process = subprocess.Popen((sys.executable, "-c", "pass"))
    process.wait()
    return process.pid


def test_job_request_roundtrip_and_source_field_rules(tmp_path: Path) -> None:
    online = _request("a1b2c3d4e5f60718", supersedes="0011223344556677")
    online_path = tmp_path / "online.json"
    model.write_job_request(online_path, online)
    assert model.read_job_request(online_path) == online

    local = model.JobRequest(
        job_id="ffeeddccbbaa9988",
        created_at_unix_ms=2000,
        source=model.JobSource.LOCAL,
        identity=_identity(),
        manifest_url=None,
        local_zip_path=str((tmp_path / "runtime.zip").resolve()),
        supersedes_job_id=None,
    )
    local_path = tmp_path / "local.json"
    model.write_job_request(local_path, local)
    assert model.read_job_request(local_path) == local

    with pytest.raises(model.JobFileError):
        model.write_job_request(
            tmp_path / "bad.json",
            model.JobRequest(
                job_id="a1b2c3d4e5f60718",
                created_at_unix_ms=1000,
                source=model.JobSource.ONLINE,
                identity=_identity(),
                manifest_url=None,
                local_zip_path=None,
                supersedes_job_id=None,
            ),
        )


def test_job_request_rejects_unknown_duplicate_schema_and_identity_drift(tmp_path: Path) -> None:
    valid = _request("a1b2c3d4e5f60718")
    path = tmp_path / "request.json"
    model.write_job_request(path, valid)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2

    mutated = dict(payload, extra_field=True)
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="未知字段"):
        model.read_job_request(path)

    path.write_text(
        '{"schema_version": 2, "schema_version": 2}\n',
        encoding="utf-8",
    )
    with pytest.raises(model.JobFileError, match="重复字段"):
        model.read_job_request(path)

    mutated = dict(payload, schema_version=99)
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="schema_version"):
        model.read_job_request(path)

    mutated = dict(payload, schema_version=1)
    path.write_text(json.dumps(mutated), encoding="utf-8")
    assert model.read_job_request(path) == valid

    legacy_target = {
        "artifact_id": "runtime-r1",
        "platform": "macos",
        "arch": "arm64",
        "cef_version": "cef-1",
        "chromium_version": "chr-1",
        "web_protocol": 12,
        "bridge_abi": 1,
        "nexus_web_ui_version": "0.1.0",
        "url": "https://packages.test/runtime-r1.zip",
        "size_bytes": 100,
        "unpacked_size_bytes": 200,
        "sha256": "a" * 64,
    }
    mutated = dict(payload, schema_version=1, purpose="compatible_update", target=legacy_target)
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="缺少运行组件发布序号"):
        model.read_job_request(path)

    identity = dict(payload["identity"], unexpected="x")
    mutated = dict(payload, identity=identity)
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="未知字段"):
        model.read_job_request(path)

    identity = dict(payload["identity"], web_protocol=True)
    mutated = dict(payload, identity=identity)
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="web_protocol"):
        model.read_job_request(path)

    mutated = dict(payload, supersedes_job_id="../escape")
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="supersedes_job_id"):
        model.read_job_request(path)

    mutated = dict(payload, job_id="../escape")
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="job_id"):
        model.read_job_request(path)

    mutated = dict(payload, supersedes_job_id=payload["job_id"])
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="不能指向当前作业"):
        model.read_job_request(path)

    mutated = dict(payload, created_at_unix_ms=-1)
    path.write_text(json.dumps(mutated), encoding="utf-8")
    with pytest.raises(model.JobFileError, match="created_at_unix_ms"):
        model.read_job_request(path)


def test_job_control_roundtrip_and_strict_rejection(tmp_path: Path) -> None:
    path = tmp_path / "control.json"
    model.write_job_control(path, model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL))
    assert model.read_job_control(path) == model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL)

    path.write_text('{"schema_version": 1, "command": "cancel"}\n', encoding="utf-8")
    with pytest.raises(model.JobFileError, match="command"):
        model.read_job_control(path)


def test_job_state_strict_validation(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    model.write_job_state(path, _state(), durable=True)
    assert model.read_job_state(path) == _state()

    payload = json.loads(path.read_text(encoding="utf-8"))
    for key, value, match in (
        ("sequence", 0, "sequence"),
        ("status", "done", "status"),
        ("downloaded_bytes", -1, "downloaded_bytes"),
        ("total_bytes", True, "total_bytes"),
        ("speed_bytes_per_second", -0.5, "speed_bytes_per_second"),
        ("speed_bytes_per_second", float("nan"), "speed_bytes_per_second"),
        ("speed_bytes_per_second", 10**4000, "speed_bytes_per_second"),
        ("downloaded_bytes", 101, "total_bytes"),
        ("commit_started", 1, "commit_started"),
        ("error_code", "network", "error_code"),
        ("status", "error", "error_code"),
    ):
        mutated = dict(payload, **{key: value})
        path.write_text(json.dumps(mutated), encoding="utf-8")
        with pytest.raises(model.JobFileError, match=match):
            model.read_job_state(path)


@pytest.mark.parametrize(
    "payload",
    (
        pytest.param(b"\xff\xfe\xfa", id="invalid-utf8"),
        pytest.param(b"{", id="malformed-json"),
        pytest.param(("[" * 10_000 + "]" * 10_000).encode("ascii"), id="excessive-json-nesting"),
        pytest.param(b"9" * 5000, id="oversized-json-integer"),
    ),
)
def test_job_state_wraps_unreadable_json(payload: bytes, tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_bytes(payload)

    with pytest.raises(model.JobFileError, match="state.json 无法读取"):
        model.read_job_state(path)


def test_job_state_rejects_oversized_file(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_bytes(b" " * (model._JOB_FILE_MAX_BYTES + 1))

    with pytest.raises(model.JobFileError, match="超过大小限制"):
        model.read_job_state(path)


def test_job_state_writer_keeps_monotonic_sequence_across_resume(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    writer = worker.JobStateWriter(path)
    first = writer.write(_state(sequence=0), durable=False)
    second = writer.write(_state(sequence=0), durable=True)
    assert first.sequence == 1
    assert second.sequence == 2
    assert model.read_job_state(path).sequence == 2

    resumed = worker.JobStateWriter(path, initial_sequence=model.read_job_state(path).sequence)
    third = resumed.write(_state(sequence=0), durable=False)
    assert third.sequence == 3


@pytest.mark.skipif(os.name != "nt", reason="Windows is the only platform with replace sharing races")
def test_atomic_json_write_retries_short_windows_replace_contention(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    from nexus_web.runtime.availability.package import file_operations

    path = tmp_path / "state.json"
    real_replace = file_operations.os.replace
    attempts = 0
    sleeps: list[float] = []

    def replace_after_contention(source: Path, destination: Path) -> None:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise PermissionError("injected Windows sharing violation")
        real_replace(source, destination)

    monkeypatch.setattr(file_operations.os, "replace", replace_after_contention)
    monkeypatch.setattr(file_operations.time, "sleep", sleeps.append)

    model.write_json_text_atomic(path, '{"status": "ok"}\n', durable=False)

    assert json.loads(path.read_text(encoding="utf-8")) == {"status": "ok"}
    assert attempts == 3
    assert sleeps == [0.005, 0.01]


def test_pipeline_stage_leaves_artifact_lock_wait_state(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    writer = worker.JobStateWriter(path)
    initial = writer.write(_state(sequence=0), durable=True)
    reporter = worker._PipelineReporter(writer, initial)

    reporter.report_lock_wait()
    assert model.read_job_state(path).status is model.TaskStatus.WAITING

    reporter.begin_stage(model.WorkStage.VERIFY)
    resumed = model.read_job_state(path)
    assert resumed.status is model.TaskStatus.RUNNING
    assert resumed.stage is model.WorkStage.VERIFY

    reporter.begin_stage(model.WorkStage.VERIFY)
    assert model.read_job_state(path).sequence == resumed.sequence


def test_create_persists_request_and_control_before_any_launch(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)

    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")

    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    request = model.read_job_request(paths.request_path)
    assert request.job_id == job_id
    assert request.source is model.JobSource.ONLINE
    assert request.identity == _identity()
    assert model.read_job_control(paths.control_path) == model.JobControl(model.ControlCommand.NONE)

    second = jobs.create(
        source=model.JobSource.LOCAL,
        local_zip_path=tmp_path / "pkg.zip",
        supersedes_job_id=job_id,
    )
    assert second != job_id
    assert paths.job_dir.is_dir()
    superseding = model.read_job_request(model.job_paths_for(tmp_path / "jobs", second).request_path)
    assert superseding.supersedes_job_id == job_id

    jobs.discard(job_id)
    assert not paths.job_dir.exists()


def test_create_rejects_busy_leftover_and_locked_jobs(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    first = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")

    with pytest.raises(JobBusyError, match="unfinished"):
        jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")

    lock = SystemFileLock(model.job_paths_for(tmp_path / "jobs", first).worker_lock_path)
    lock.acquire()
    try:
        with pytest.raises(JobBusyError, match="running worker"):
            jobs.create(
                source=model.JobSource.LOCAL,
                local_zip_path=tmp_path / "pkg.zip",
                supersedes_job_id=first,
            )
        assert model.job_paths_for(tmp_path / "jobs", first).job_dir.is_dir()
    finally:
        lock.release()


def test_corrupt_unlocked_job_does_not_block_a_new_prompt(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    corrupt_id = "00000000000000ff"
    corrupt_paths = model.job_paths_for(tmp_path / "jobs", corrupt_id)
    corrupt_paths.job_dir.mkdir(parents=True)
    corrupt_paths.request_path.write_text("{broken\n", encoding="utf-8")

    created = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    assert corrupt_paths.job_dir.is_dir()
    assert model.job_paths_for(tmp_path / "jobs", created).job_dir.is_dir()


def test_corrupt_locked_job_still_blocks_a_new_prompt(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    corrupt_id = "00000000000000ff"
    corrupt_paths = model.job_paths_for(tmp_path / "jobs", corrupt_id)
    corrupt_paths.job_dir.mkdir(parents=True)
    corrupt_paths.request_path.write_text("{broken\n", encoding="utf-8")
    lock = SystemFileLock(corrupt_paths.worker_lock_path)
    lock.acquire()
    try:
        scan = jobs.scan()
        assert corrupt_id in scan.skipped_job_ids
        assert corrupt_id in scan.locked_job_ids
        with pytest.raises(JobBusyError):
            jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    finally:
        lock.release()


def test_create_does_not_supersede_worker_during_launch_before_lock(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    first = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    first_paths = model.job_paths_for(tmp_path / "jobs", first)
    jobs.start(first)

    with pytest.raises(JobBusyError, match="running worker"):
        jobs.create(
            source=model.JobSource.LOCAL,
            local_zip_path=tmp_path / "pkg.zip",
            supersedes_job_id=first,
        )
    assert first_paths.job_dir.is_dir()

    launcher.handle.exit_code = 0
    second = jobs.create(
        source=model.JobSource.LOCAL,
        local_zip_path=tmp_path / "pkg.zip",
        supersedes_job_id=first,
    )
    assert second != first
    assert first_paths.job_dir.is_dir()
    jobs.discard(first)
    assert not first_paths.job_dir.exists()


def test_start_resets_control_builds_expected_argv_and_hides_handle(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.PAUSE))

    assert jobs.start(job_id) is None  # type: ignore[func-returns-value]

    assert model.read_job_control(paths.control_path) == model.JobControl(model.ControlCommand.NONE)
    assert len(launcher.launches) == 1
    launch = launcher.launches[0]
    assert launch.argv == (sys.executable, str(_WORKER_PATH), str(paths.job_dir), str(os.getpid()))
    assert launch.stderr_path == paths.worker_stderr_path

    lock = SystemFileLock(paths.worker_lock_path)
    lock.acquire()
    try:
        with pytest.raises(JobBusyError):
            jobs.start(job_id)
    finally:
        lock.release()
    assert len(launcher.launches) == 1

    with pytest.raises(JobNotFoundError):
        jobs.start("0011223344556677")


def test_worker_argv_matches_blender_420_and_421_launch_shapes(tmp_path: Path) -> None:
    job_dir = tmp_path / "job"
    argv_420 = job_runtime.build_worker_argv(python_launch=("/blender/python",), job_dir=job_dir, parent_pid=42)
    assert argv_420 == ("/blender/python", str(_WORKER_PATH), str(job_dir), "42")
    argv_421 = job_runtime.build_worker_argv(
        python_launch=("/blender/python", "-E", "--python-use-system-env"),
        job_dir=job_dir,
        parent_pid=42,
    )
    assert argv_421 == ("/blender/python", "-E", "--python-use-system-env", str(_WORKER_PATH), str(job_dir), "42")


def test_pause_only_applies_to_a_live_download(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)

    assert jobs.pause(job_id) is False

    model.write_job_state(paths.state_path, _state(stage=model.WorkStage.DOWNLOAD), durable=True)
    jobs.start(job_id)
    assert jobs.pause(job_id) is True
    assert model.read_job_control(paths.control_path) == model.JobControl(model.ControlCommand.PAUSE)

    model.write_job_state(paths.state_path, _state(sequence=2, stage=model.WorkStage.VERIFY), durable=True)
    assert jobs.pause(job_id) is False


def test_snapshot_turns_missing_state_without_worker_into_retryable_error(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")

    interrupted = jobs.snapshot(job_id)
    assert interrupted.status is model.TaskStatus.ERROR
    assert interrupted.error_code is model.ErrorCode.WORKER
    assert interrupted.worker_alive is False


def test_snapshot_keeps_last_valid_state_on_corruption_and_regression(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)

    jobs.start(job_id)
    prompt = jobs.snapshot(job_id)
    assert prompt.status is model.TaskStatus.PROMPT
    assert prompt.worker_alive is True
    model.write_job_state(paths.state_path, _state(sequence=5), durable=True)
    snapshot = jobs.snapshot(job_id)
    assert snapshot.status is model.TaskStatus.RUNNING
    assert snapshot.stage is model.WorkStage.DOWNLOAD
    assert snapshot.downloaded_bytes == 10

    paths.state_path.write_text("{broken\n", encoding="utf-8")
    assert jobs.snapshot(job_id).downloaded_bytes == 10

    model.write_job_state(paths.state_path, _state(sequence=2, status=model.TaskStatus.PAUSED), durable=True)
    regressed = jobs.snapshot(job_id)
    assert regressed.status is model.TaskStatus.RUNNING
    assert regressed.downloaded_bytes == 10


@pytest.mark.parametrize(
    ("status", "stage", "exit_code"),
    (
        pytest.param(model.TaskStatus.RUNNING, model.WorkStage.DOWNLOAD, 1, id="running"),
        pytest.param(model.TaskStatus.WAITING, model.WorkStage.DOWNLOAD, 1, id="download-lock"),
        pytest.param(model.TaskStatus.WAITING, model.WorkStage.NONE, 0, id="install-authorization"),
        pytest.param(model.TaskStatus.WAITING, model.WorkStage.INSTALL, 1, id="install-lock"),
    ),
)
def test_snapshot_turns_dead_active_worker_into_retryable_error(
    status: model.TaskStatus,
    stage: model.WorkStage,
    exit_code: int,
    tmp_path: Path,
) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    jobs.start(job_id)
    model.write_job_state(paths.state_path, _state(status=status, stage=stage), durable=True)

    launcher.handle.exit_code = exit_code
    snapshot = jobs.snapshot(job_id)

    assert snapshot.status is model.TaskStatus.ERROR
    assert snapshot.error_code is model.ErrorCode.WORKER
    assert snapshot.error_message == f"runtime downloader worker exited unexpectedly with code {exit_code}"
    assert snapshot.worker_alive is False
    assert snapshot.last_worker_exit_code == exit_code


@pytest.mark.parametrize("commit_started", (False, True))
def test_snapshot_preserves_dead_waiting_start_for_parent_handoff(tmp_path: Path, commit_started: bool) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    jobs.start(job_id)
    model.write_job_state(
        paths.state_path,
        _state(status=model.TaskStatus.WAITING, stage=model.WorkStage.START, commit_started=commit_started),
        durable=True,
    )

    launcher.handle.exit_code = 0
    snapshot = jobs.snapshot(job_id)

    assert snapshot.status is model.TaskStatus.WAITING
    assert snapshot.stage is model.WorkStage.START
    assert snapshot.error_code is None
    assert snapshot.worker_alive is False


def test_snapshot_reads_final_state_after_observing_worker_exit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    jobs.start(job_id)
    model.write_job_state(paths.state_path, _state(sequence=1), durable=True)

    def finish_pause(_job_id: str, _paths: model.JobPaths) -> bool:
        model.write_job_state(
            paths.state_path,
            _state(sequence=2, status=model.TaskStatus.PAUSED),
            durable=True,
        )
        return False

    monkeypatch.setattr(jobs, "_worker_alive", finish_pause)

    snapshot = jobs.snapshot(job_id)
    assert snapshot.status is model.TaskStatus.PAUSED
    assert snapshot.error_code is None


def test_worker_restart_accepts_fresh_sequence_after_corrupt_snapshot(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    model.write_job_state(paths.state_path, _state(sequence=9, status=model.TaskStatus.PAUSED), durable=True)
    assert jobs.snapshot(job_id).status is model.TaskStatus.PAUSED

    paths.state_path.write_text("{broken\n", encoding="utf-8")
    assert jobs.snapshot(job_id).status is model.TaskStatus.PAUSED
    jobs.start(job_id)

    model.write_job_state(
        paths.state_path,
        _state(sequence=1, status=model.TaskStatus.RUNNING, stage=model.WorkStage.VERIFY),
        durable=True,
    )
    restarted = jobs.snapshot(job_id)
    assert restarted.status is model.TaskStatus.RUNNING
    assert restarted.stage is model.WorkStage.VERIFY


def test_scan_selects_one_compatible_job_deterministically(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    jobs_root = tmp_path / "jobs"

    older = _write_job_dir(jobs_root, _request("00000000000000aa", created=2000))
    newer = _write_job_dir(jobs_root, _request("00000000000000bb", created=1000))
    scan = jobs.scan()
    assert scan.resume_candidate is not None
    assert scan.resume_candidate.job_id == "00000000000000bb"

    incompatible_request = model.JobRequest(
        job_id="00000000000000cc",
        created_at_unix_ms=500,
        source=model.JobSource.ONLINE,
        identity=_other_identity(),
        manifest_url="https://example.test/m.json",
        local_zip_path=None,
        supersedes_job_id=None,
    )
    _write_job_dir(jobs_root, incompatible_request)
    (jobs_root / "not a job").mkdir()
    corrupt = jobs_root / "00000000000000dd"
    corrupt.mkdir()
    corrupt.joinpath("request.json").write_text("{broken\n", encoding="utf-8")

    scan = jobs.scan()
    assert scan.resume_candidate is not None
    assert scan.resume_candidate.job_id == "00000000000000bb"
    assert set(scan.skipped_job_ids) == {"00000000000000cc", "00000000000000dd", "not a job"}

    lock = SystemFileLock(newer.worker_lock_path)
    lock.acquire()
    try:
        scan = jobs.scan()
        assert scan.resume_candidate is not None
        assert scan.resume_candidate.job_id == "00000000000000aa"
        assert scan.locked_job_ids == ("00000000000000bb",)
    finally:
        lock.release()

    superseding = _write_job_dir(
        jobs_root,
        _request("00000000000000ee", created=3000, supersedes="00000000000000aa"),
    )
    del superseding
    superseded_lock = SystemFileLock(older.worker_lock_path)
    superseded_lock.acquire()
    try:
        scan = jobs.scan()
        assert scan.resume_candidate is not None
        assert scan.resume_candidate.job_id == "00000000000000bb"
        assert scan.locked_job_ids == ("00000000000000aa",)
    finally:
        superseded_lock.release()

    shutil.rmtree(newer.job_dir)
    scan = jobs.scan()
    assert scan.resume_candidate is not None
    assert scan.resume_candidate.job_id == "00000000000000ee"
    del older


def test_discard_removes_directory_only_when_unlocked(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)

    lock = SystemFileLock(paths.worker_lock_path)
    lock.acquire()
    try:
        with pytest.raises(JobBusyError):
            jobs.discard(job_id)
        assert paths.job_dir.is_dir()
    finally:
        lock.release()

    jobs.discard(job_id)
    assert not paths.job_dir.exists()


def test_discard_preserves_worker_during_launch_before_lock(tmp_path: Path) -> None:
    launcher = _RecordingLauncher()
    jobs = _job_manager(tmp_path, launcher)
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    jobs.start(job_id)

    with pytest.raises(JobBusyError):
        jobs.discard(job_id)
    assert paths.job_dir.is_dir()

    launcher.handle.exit_code = 0
    jobs.discard(job_id)
    assert not paths.job_dir.exists()


def test_worker_subprocess_reports_classified_error_for_missing_local_zip(tmp_path: Path) -> None:
    local_request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1000,
        source=model.JobSource.LOCAL,
        identity=_identity(),
        manifest_url=None,
        local_zip_path=str(tmp_path / "runtime.zip"),
        supersedes_job_id=None,
    )
    paths = _write_job_dir(tmp_path / "jobs", local_request)

    result = subprocess.run(
        (sys.executable, str(_WORKER_PATH), str(paths.job_dir), str(os.getpid())),
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    state = model.read_job_state(paths.state_path)
    assert state.status is model.TaskStatus.ERROR
    assert state.error_code is model.ErrorCode.INVALID_PACKAGE
    assert state.sequence >= 1
    assert "invalid_package" in result.stderr


def test_worker_subprocess_exits_cleanly_when_parent_is_gone(tmp_path: Path) -> None:
    paths = _write_job_dir(tmp_path / "jobs", _request(model.generate_job_id()))

    result = subprocess.run(
        (sys.executable, str(_WORKER_PATH), str(paths.job_dir), str(_dead_pid())),
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0
    assert not paths.state_path.exists()


def test_worker_subprocess_never_touches_state_when_lock_is_held(tmp_path: Path) -> None:
    paths = _write_job_dir(tmp_path / "jobs", _request(model.generate_job_id()))
    lock = SystemFileLock(paths.worker_lock_path)
    lock.acquire()
    try:
        result = subprocess.run(
            (sys.executable, str(_WORKER_PATH), str(paths.job_dir), str(os.getpid())),
            check=False,
            capture_output=True,
            text=True,
        )
    finally:
        lock.release()

    assert result.returncode == 5
    assert "lock" in result.stderr
    assert not paths.state_path.exists()


def test_check_work_control_pause_stop_and_parent_rules(tmp_path: Path) -> None:
    control_path = tmp_path / "control.json"
    model.write_job_control(control_path, model.JobControl(model.ControlCommand.PAUSE))

    with pytest.raises(model.PauseRequested):
        worker.check_work_control(control_path=control_path, parent_pid=os.getpid(), stage=model.WorkStage.DOWNLOAD)
    worker.check_work_control(control_path=control_path, parent_pid=os.getpid(), stage=model.WorkStage.FETCH)

    model.write_job_control(control_path, model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL))
    with pytest.raises(model.StopRequested):
        worker.check_work_control(control_path=control_path, parent_pid=os.getpid(), stage=model.WorkStage.FETCH)
    with pytest.raises(model.StopRequested):
        worker.check_work_control(control_path=control_path, parent_pid=os.getpid(), stage=model.WorkStage.VERIFY)

    model.write_job_control(control_path, model.JobControl(model.ControlCommand.NONE))
    with pytest.raises(model.ParentGone):
        worker.check_work_control(control_path=control_path, parent_pid=_dead_pid(), stage=model.WorkStage.FETCH)

    control_path.write_text("{broken\n", encoding="utf-8")
    worker.check_work_control(control_path=control_path, parent_pid=os.getpid(), stage=model.WorkStage.DOWNLOAD)


def test_wait_for_install_allowed_command_transitions(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    control_path = tmp_path / "control.json"
    model.write_job_control(control_path, model.JobControl(model.ControlCommand.NONE))

    commands = iter((model.ControlCommand.NONE, model.ControlCommand.INSTALL_ALLOWED))

    def allow_after_two_polls(_seconds: float) -> None:
        model.write_job_control(control_path, model.JobControl(next(commands)))

    monkeypatch.setattr(worker.time, "sleep", allow_after_two_polls)
    worker.wait_for_install_allowed(
        control_path=control_path,
        parent_pid=os.getpid(),
        stage=model.WorkStage.NONE,
    )

    def stop_next_poll(_seconds: float) -> None:
        model.write_job_control(control_path, model.JobControl(model.ControlCommand.STOP_BEFORE_INSTALL))

    model.write_job_control(control_path, model.JobControl(model.ControlCommand.NONE))
    monkeypatch.setattr(worker.time, "sleep", stop_next_poll)
    with pytest.raises(model.StopRequested):
        worker.wait_for_install_allowed(
            control_path=control_path,
            parent_pid=os.getpid(),
            stage=model.WorkStage.NONE,
        )


def test_job_manager_starts_real_worker_end_to_end(tmp_path: Path) -> None:
    jobs = _job_manager(tmp_path, job_runtime.SubprocessWorkerLauncher())
    job_id = jobs.create(source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)

    jobs.start(job_id)
    assert jobs.wait_for_exit(job_id, timeout_seconds=15.0)
    snapshot = jobs.snapshot(job_id)
    assert snapshot.status is model.TaskStatus.ERROR
    assert snapshot.error_code is model.ErrorCode.INVALID_PACKAGE
    assert snapshot.worker_alive is False
    assert snapshot.last_worker_exit_code == 0
    assert "invalid_package" in paths.worker_stderr_path.read_text(encoding="utf-8")


def test_optional_failure_facts_are_bound_to_state_and_redact_credentials(tmp_path: Path) -> None:
    from nexus_web.runtime_downloader.diagnostics import failure_facts, read_failure, write_failure
    from nexus_web.runtime_downloader.transfer import TransferError

    paths = model.job_paths_for(tmp_path, "1234567890abcdef")
    from dataclasses import replace

    state = replace(
        _state(status=model.TaskStatus.ERROR), error_code=model.ErrorCode.NETWORK, error_message="download refused"
    )
    model.write_job_state(paths.state_path, state, durable=True)
    error = TransferError(
        model.ErrorCode.NETWORK,
        "HTTP 403 https://user:password@packages.test/runtime.zip?token=secret",
        http_status=403,
    )
    facts = failure_facts(error)
    write_failure(paths.job_dir / "failure.json", state, facts)
    loaded = read_failure(paths.job_dir, state.sequence, state.stage.value)
    assert loaded is not None and loaded.reason == "access_denied"
    assert "password" not in loaded.detail and "secret" not in loaded.detail
    assert read_failure(paths.job_dir, state.sequence + 1, state.stage.value) is None
    assert read_failure(paths.job_dir, state.sequence, model.WorkStage.INSTALL.value) is None
    assert model.read_job_state(paths.state_path) == state
    (paths.job_dir / "failure.json").write_bytes(b"{")
    assert read_failure(paths.job_dir, state.sequence, state.stage.value) is None


def test_recovery_respects_the_frozen_legacy_worker_entry(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from collections.abc import Callable
    from typing import cast

    from qa.tests.runtime._runtime_fixtures import _controller, _FakeServices

    fixtures = Path(__file__).with_name("fixtures")
    lock_scope: dict[str, object] = {
        "__name__": "frozen_legacy_lock",
        "__package__": "nexus_web.runtime.availability.package",
    }
    exec(compile((fixtures / "legacy_lock.py.fixture").read_text(), "frozen_legacy_lock", "exec"), lock_scope)
    controller = _controller(tmp_path, _RecordingLauncher(), _FakeServices())
    job = controller._jobs.create(source=model.JobSource.LOCAL, local_zip_path=tmp_path / "runtime.zip")
    calls: list[None] = []
    monkeypatch.setattr(controller._install_orchestrator, "recover_pending_update", lambda: calls.append(None))

    def legacy_body(_paths: model.JobPaths, _parent: int) -> int:
        controller.prepare_recovery()
        controller.pump()
        assert calls == []
        return 0

    scope: dict[str, object] = {
        "Path": Path,
        "JobPaths": model.JobPaths,
        "SystemFileLock": lock_scope["SystemFileLock"],
        "os": os,
        "sys": sys,
        "_EXIT_LOCK_HELD": 5,
        "_run_locked": legacy_body,
    }
    exec(compile((fixtures / "legacy_worker.py.fixture").read_text(), "frozen_legacy_worker", "exec"), scope)
    run = cast(Callable[[Path, int], int], scope["run_worker"])
    assert run(model.job_paths_for(tmp_path / "jobs", job).job_dir, os.getpid()) == 0
    controller.pump()
    assert calls == [None]


def test_worker_entry_does_not_recreate_a_retired_job(tmp_path: Path) -> None:
    jobs = _job_manager(tmp_path, _RecordingLauncher())
    job_id = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job_id)
    assert not jobs.is_worker_alive(job_id)
    assert not paths.worker_lock_path.exists()
    jobs.discard(job_id)
    assert worker.run_worker(paths.job_dir, os.getpid()) == 3
    assert not paths.job_dir.exists()
    assert (paths.job_dir.parent / ".lifecycle.lock").is_file()


def test_new_request_cannot_supersede_a_referenced_transaction(tmp_path: Path) -> None:
    from nexus_web.runtime.availability.package.install import public_runtime_layout
    from nexus_web.runtime_downloader import compatible_update
    from nexus_web.runtime_downloader.controller_contracts import DownloaderError

    jobs = _job_manager(tmp_path, _RecordingLauncher())
    original = jobs.create(source=model.JobSource.LOCAL, local_zip_path=tmp_path / "original.zip")
    layout = public_runtime_layout(jobs._identity.platform, jobs._identity.arch)
    compatible_update._write_marker(
        layout, compatible_update.CompatibleUpdateMarker(original, None, "candidate", "prepared")
    )
    with pytest.raises(DownloaderError, match="still references"):
        jobs.create(source=model.JobSource.LOCAL, local_zip_path=tmp_path / "other.zip", supersedes_job_id=original)
    candidate = jobs.scan().resume_candidate
    assert candidate is not None and candidate.job_id == original
    assert [path.name for path in (tmp_path / "jobs").iterdir() if path.is_dir()] == [original]


@pytest.mark.parametrize(
    ("code", "status", "expected"),
    (
        (model.ErrorCode.NETWORK, 403, "access_denied"),
        (model.ErrorCode.NETWORK, 404, "not_found"),
        (model.ErrorCode.NETWORK, 416, "range"),
        (model.ErrorCode.INVALID_PACKAGE, None, "invalid_package"),
    ),
)
@pytest.mark.parametrize("scheme", ("https", "HTTPS"))
def test_failure_reason_preserves_classification_over_os_error_causes(
    code: model.ErrorCode, status: int | None, expected: str, scheme: str
) -> None:
    from email.message import Message
    from urllib.error import HTTPError

    from nexus_web.runtime_downloader.diagnostics import failure_facts
    from nexus_web.runtime_downloader.transfer import TransferError

    url = f"{scheme}://user:password@example.test/package?token=secret"
    error = TransferError(code, f"request failed: {url}", http_status=status)
    error.__cause__ = HTTPError(url, status or 400, "failure", Message(), None)
    facts = failure_facts(error)
    assert facts.reason == expected
    assert facts.location is None
    assert "password" not in facts.detail and "secret" not in facts.detail


def test_snapshot_exposes_the_persisted_failure_details(tmp_path: Path) -> None:
    from dataclasses import replace

    from nexus_web.runtime_downloader.diagnostics import FailureFacts, write_failure

    jobs = _job_manager(tmp_path, _RecordingLauncher())
    job = jobs.create(source=model.JobSource.ONLINE, manifest_url="https://example.test/m.json")
    paths = model.job_paths_for(tmp_path / "jobs", job)
    state = replace(
        _state(sequence=1),
        status=model.TaskStatus.ERROR,
        error_code=model.ErrorCode.INSTALL,
        error_message="original preparation failed",
    )
    model.write_job_state(paths.state_path, state, durable=True)
    write_failure(
        paths.job_dir / "failure.json",
        state,
        FailureFacts("cleanup", "preparation failed; temporary files could not be removed"),
    )
    snapshot = jobs.snapshot(job)
    assert snapshot.error_message == "preparation failed; temporary files could not be removed"
