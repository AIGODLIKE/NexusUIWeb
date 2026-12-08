from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from nexus_web.runtime_downloader import model, worker
from nexus_web.runtime_downloader.transfer import (
    source_key_for_manifest_url,
)
from qa.tests.runtime.runtime_downloader._transfer_fixtures import (
    _artifact,
    _identity,
    _manifest_text,
    _script,
    _ScriptedHTTPServer,
    _server_url,
)
from qa.tests.runtime.runtime_downloader._transfer_fixtures import http_server as http_server


def test_worker_pipeline_downloads_then_verifies_zip(
    http_server: _ScriptedHTTPServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = _script(http_server)
    body = os.urandom(8192)
    script.body = body
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    script.manifest_text = _manifest_text(artifact)
    monkeypatch.setenv("NEXUS_WEB_UI_CACHE_DIR", str(tmp_path / "cache-root"))
    manifest_url = _server_url(http_server, "/manifest.json")
    job_id = model.generate_job_id()
    request = model.JobRequest(
        job_id=job_id,
        created_at_unix_ms=1000,
        source=model.JobSource.ONLINE,
        identity=_identity(),
        manifest_url=manifest_url,
        local_zip_path=None,
        supersedes_job_id=None,
    )
    jobs_root = tmp_path / "jobs"
    paths = model.job_paths_for(jobs_root, job_id)
    model.write_job_request(paths.request_path, request)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.NONE))

    result = subprocess.run(
        (sys.executable, str(Path(worker.__file__).resolve()), str(paths.job_dir), str(os.getpid())),
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "NEXUS_WEB_UI_CACHE_DIR": str(tmp_path / "cache-root")},
    )

    assert result.returncode == 0, result.stderr
    state = model.read_job_state(paths.state_path)
    assert state.status is model.TaskStatus.ERROR
    assert state.error_code is model.ErrorCode.INVALID_PACKAGE
    assert state.artifact_id == artifact.artifact_id
    assert state.downloaded_bytes == len(body)
    source_key = source_key_for_manifest_url(manifest_url)
    zip_path = (
        tmp_path
        / "cache-root"
        / "runtime_cache"
        / "v1"
        / "downloads"
        / source_key
        / f"artifact-{artifact.artifact_id}.zip"
    )
    assert zip_path.read_bytes() == body


def test_worker_pause_and_resume_across_processes(http_server: _ScriptedHTTPServer, tmp_path: Path) -> None:
    script = _script(http_server)
    body = os.urandom(1 << 20)
    script.body = body
    script.throttle_seconds = 0.02
    artifact = _artifact(
        url=_server_url(http_server, "/runtime.zip"),
        size=len(body),
        sha256=hashlib.sha256(body).hexdigest(),
    )
    script.manifest_text = _manifest_text(artifact)
    manifest_url = _server_url(http_server, "/manifest.json")
    job_id = model.generate_job_id()
    request = model.JobRequest(
        job_id=job_id,
        created_at_unix_ms=1000,
        source=model.JobSource.ONLINE,
        identity=_identity(),
        manifest_url=manifest_url,
        local_zip_path=None,
        supersedes_job_id=None,
    )
    jobs_root = tmp_path / "jobs"
    paths = model.job_paths_for(jobs_root, job_id)
    model.write_job_request(paths.request_path, request)
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.NONE))
    env = {**os.environ, "NEXUS_WEB_UI_CACHE_DIR": str(tmp_path / "cache-root")}

    with subprocess.Popen(
        (sys.executable, str(Path(worker.__file__).resolve()), str(paths.job_dir), str(os.getpid())),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    ) as first:
        try:
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                if paths.state_path.exists():
                    try:
                        state = model.read_job_state(paths.state_path)
                    except model.JobFileError:
                        continue
                    if state.stage is model.WorkStage.DOWNLOAD and state.downloaded_bytes > 0:
                        break
                time.sleep(0.05)
            else:
                raise AssertionError("worker never reached download progress")
            model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.PAUSE))
            _, first_stderr = first.communicate(timeout=20)
            assert first.returncode == 0, first_stderr
        finally:
            if first.poll() is None:
                first.kill()
                first.wait()

    paused_state = model.read_job_state(paths.state_path)
    assert paused_state.status is model.TaskStatus.PAUSED
    assert paused_state.stage is model.WorkStage.DOWNLOAD
    paused_bytes = paused_state.downloaded_bytes
    assert 0 < paused_bytes < len(body)

    script.throttle_seconds = 0.0
    model.write_job_control(paths.control_path, model.JobControl(model.ControlCommand.NONE))
    second = subprocess.run(
        (sys.executable, str(Path(worker.__file__).resolve()), str(paths.job_dir), str(os.getpid())),
        check=False,
        capture_output=True,
        text=True,
        env=env,
    )
    assert second.returncode == 0, second.stderr
    resumed_state = model.read_job_state(paths.state_path)
    assert resumed_state.status is model.TaskStatus.ERROR
    assert resumed_state.error_code is model.ErrorCode.INVALID_PACKAGE
    assert resumed_state.downloaded_bytes == len(body)
    source_key = source_key_for_manifest_url(manifest_url)
    zip_path = (
        tmp_path
        / "cache-root"
        / "runtime_cache"
        / "v1"
        / "downloads"
        / source_key
        / f"artifact-{artifact.artifact_id}.zip"
    )
    assert zip_path.read_bytes() == body
    ranged = [request for request in script.requests if "Range" in request]
    assert ranged, "resume must send a Range request"


def test_repair_remembers_selected_bytes_across_restarts(tmp_path: Path) -> None:
    from nexus_web.runtime_downloader.prepared_package import PackageError
    from nexus_web.runtime_downloader.selection import remember_selection

    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1,
        source=model.JobSource.LOCAL,
        identity=_identity(),
        manifest_url=None,
        local_zip_path=str(tmp_path / "runtime.zip"),
        supersedes_job_id=None,
    )
    paths = model.JobPaths(tmp_path)
    record = tmp_path / "selection.json"
    remember_selection(request, paths, "1" * 64)
    remember_selection(request, paths, "1" * 64)
    original = record.read_bytes()
    with pytest.raises(PackageError) as changed:
        remember_selection(request, paths, "2" * 64)
    assert changed.value.code is model.ErrorCode.TARGET_CHANGED and record.read_bytes() == original
    for corrupt in (b"null", b'{"selection":1,"selection":2}', b"[" * 3000 + b"]" * 3000, b"x" * 65537):
        record.write_bytes(corrupt)
        with pytest.raises(PackageError) as invalid:
            remember_selection(request, paths, "2" * 64)
        assert invalid.value.code is model.ErrorCode.INVALID_PACKAGE and record.read_bytes() == corrupt


def test_withdrawn_repair_target_requires_a_fresh_selection(tmp_path: Path) -> None:
    from nexus_web.runtime_downloader.selection import select_job_artifact
    from nexus_web.runtime_downloader.transfer import RuntimeManifest, TransferError

    request = model.JobRequest(
        job_id=model.generate_job_id(),
        created_at_unix_ms=1,
        source=model.JobSource.ONLINE,
        identity=_identity(),
        manifest_url="https://example.test/current.json",
        local_zip_path=None,
        supersedes_job_id=None,
    )
    paths = model.JobPaths(tmp_path)
    empty = RuntimeManifest(3, ())
    with pytest.raises(TransferError) as missing:
        select_job_artifact(request, paths, empty)
    assert missing.value.code is model.ErrorCode.NO_PACKAGE
    artifact = _artifact()
    assert select_job_artifact(request, paths, RuntimeManifest(3, (artifact,))) == artifact
    with pytest.raises(TransferError) as withdrawn:
        select_job_artifact(request, paths, empty)
    assert withdrawn.value.code is model.ErrorCode.TARGET_CHANGED
