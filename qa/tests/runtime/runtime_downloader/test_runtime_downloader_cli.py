from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from nexus_web.runtime.availability.package import public_runtime
from nexus_web.runtime.availability.package.macos_identity import expected_macos_runtime_identity
from nexus_web.runtime.availability.package.usage import acquire_runtime_package_usage
from nexus_web.runtime_downloader import cli, platform_identity, worker
from nexus_web.runtime_downloader.model import RuntimeCompatibilityIdentity
from qa.tests.runtime._runtime_fixtures import (
    _isolated_public_runtime_layout,
    _macos_zip,
)


class _ThreadWorkerHandle:
    """WorkerHandle backed by an in-process thread running the real worker."""

    def __init__(self, thread: threading.Thread) -> None:
        self._thread = thread

    @property
    def pid(self) -> int:
        return os.getpid()

    def poll(self) -> int | None:
        return None if self._thread.is_alive() else 0

    def kill(self) -> None:
        raise RuntimeError("thread workers cannot be killed")

    def wait(self, timeout_seconds: float) -> int | None:
        self._thread.join(timeout_seconds)
        return None if self._thread.is_alive() else 0


@pytest.fixture(autouse=True)
def macos_cli_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    expected = expected_macos_runtime_identity()
    identity = RuntimeCompatibilityIdentity(
        platform="macos",
        arch="arm64",
        cef_version=expected.cef_version,
        chromium_version=expected.chromium_version,
        web_protocol=expected.web_protocol,
        bridge_abi=expected.bridge_abi,
    )
    monkeypatch.setattr(cli, "current_compatibility_identity", lambda: identity)


class _ThreadWorkerLauncher:
    """Run the real worker pipeline in a daemon thread for CLI tests."""

    def launch(self, argv: tuple[str, ...], *, job_dir: Path, stderr_path: Path) -> _ThreadWorkerHandle:
        del job_dir, stderr_path
        thread = threading.Thread(
            target=worker.run_worker,
            args=(Path(argv[-2]).resolve(), int(argv[-1])),
            daemon=True,
        )
        thread.start()
        return _ThreadWorkerHandle(thread)


def _skip_published_hook(platform: str) -> None:
    del platform


@pytest.fixture
def skip_codesign(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nexus_web.runtime_downloader.install._published_package_hook", _skip_published_hook)


def _run_json(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, dict[str, object]]:
    exit_code = cli.main(argv, launcher=_ThreadWorkerLauncher())
    payload = json.loads(capsys.readouterr().out)
    return exit_code, payload


def test_cli_rejects_invalid_usage() -> None:
    assert cli.main(["install", "--zip", "relative/nope.zip"]) == cli.EXIT_USAGE
    assert cli.main(["install", "--zip", "/definitely/missing.zip"]) == cli.EXIT_USAGE
    assert (
        cli.main(["install", "--zip", "/tmp/x.zip", "--manifest-url", "https://example.invalid/m.json"])
        == cli.EXIT_USAGE
    )


@pytest.mark.parametrize("assume_yes", [False, True])
def test_cli_local_zip_install_success(
    assume_yes: bool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    skip_codesign: None,
) -> None:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)

    monkeypatch.setattr("builtins.input", lambda: "y")
    argv = ["install", "--zip", str(zip_path), "--json"]
    if assume_yes:
        argv.append("--yes")
    exit_code, payload = _run_json(capsys, argv)

    assert exit_code == cli.EXIT_OK
    assert payload["ok"] is True
    assert payload["code"] == "ok"
    assert payload["message"] == "已安装所选运行组件。"
    package_id = payload["package_id"]
    assert isinstance(package_id, str) and package_id
    second_exit, second = _run_json(capsys, argv)
    assert second_exit == cli.EXIT_OK and second["package_id"] == package_id
    assert second["message"] == "现有运行组件已可用。"
    pointer = public_runtime.read_current_pointer(layout)
    assert pointer.package_id == package_id
    assert layout.ready_path(package_id).is_file()
    assert layout.package_root(package_id).is_dir()


def test_cli_can_only_replay_an_unowned_handoff(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str], skip_codesign: None
) -> None:
    from nexus_web.runtime.availability.package.ownership import runtime_transaction_lock
    from nexus_web.runtime_downloader.model import default_jobs_root, read_job_state

    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    argv = ["install", "--zip", str(_macos_zip(tmp_path)), "--json", "--yes"]

    def leave_for_recovery(_manager: cli.DownloaderJobManager, _job_id: str) -> None:
        """Simulate the parent exiting before retirement of the real worker's handoff."""

    with monkeypatch.context() as interrupted:
        interrupted.setattr(cli.DownloaderJobManager, "complete", leave_for_recovery)
        assert _run_json(capsys, argv)[0] == cli.EXIT_OK
    (state_path,) = default_jobs_root().glob("*/state.json")
    original = read_job_state(state_path)
    assert original.awaiting_start
    with runtime_transaction_lock(layout):
        exit_code, result = _run_json(capsys, argv)
        assert exit_code == cli.EXIT_INSTALL_FAILED and result["code"] == "busy"
        assert read_job_state(state_path) == original
    assert _run_json(capsys, argv)[0] == cli.EXIT_OK
    assert not state_path.exists()


def test_cli_invalid_zip_rejected(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    skip_codesign: None,
) -> None:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    bogus = tmp_path / "bogus.zip"
    bogus.write_bytes(b"not a runtime package")

    exit_code, payload = _run_json(capsys, ["install", "--zip", str(bogus), "--json", "--yes"])

    assert exit_code == cli.EXIT_INVALID_PACKAGE
    assert payload["code"] == "invalid_package"
    assert not layout.current_pointer_path.is_file()


@pytest.mark.parametrize("same_name", [True, False])
def test_cli_new_confirmation_can_replace_rejected_zip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    skip_codesign: None,
    same_name: bool,
) -> None:
    from nexus_web.runtime.availability.package.ownership import runtime_transaction_lock
    from nexus_web.runtime_downloader.model import default_jobs_root

    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    chosen = tmp_path / "selected.zip"
    chosen.write_bytes(b"damaged")
    command = ["install", "--yes", "--json", "--zip"]
    assert _run_json(capsys, [*command, str(chosen)])[0] == cli.EXIT_INVALID_PACKAGE
    valid = _macos_zip(tmp_path)
    if same_name:
        chosen.write_bytes(valid.read_bytes())
        valid = chosen
    (original,) = default_jobs_root().glob("*/request.json")
    with runtime_transaction_lock(layout):
        assert _run_json(capsys, [*command, str(valid)])[1]["code"] == "busy"
        assert list(default_jobs_root().glob("*/request.json")) == [original]
    assert _run_json(capsys, [*command, str(valid)])[0] == cli.EXIT_OK


def test_cli_changed_target_requires_another_explicit_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], skip_codesign: None
) -> None:
    from nexus_web.runtime_downloader.model import JobSource, job_paths_for
    from nexus_web.runtime_downloader.selection import remember_selection

    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    manager = cli.DownloaderJobManager(
        jobs_root=cli.default_jobs_root(),
        identity=cli.current_compatibility_identity(),
        python_launch=(sys.executable,),
        launcher=_ThreadWorkerLauncher(),
    )
    valid = _macos_zip(tmp_path)
    job = manager.create(source=JobSource.LOCAL, local_zip_path=valid)
    remember_selection(manager.read_request(job), job_paths_for(cli.default_jobs_root(), job), "a" * 64)
    command = ["install", "--zip", str(valid), "--yes", "--json"]
    assert _run_json(capsys, command)[1]["code"] == "target_changed"
    assert not layout.current_pointer_path.exists()
    assert _run_json(capsys, command)[0] == cli.EXIT_OK


def test_cli_in_use_rejected_after_successful_install(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    skip_codesign: None,
) -> None:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)
    exit_code, payload = _run_json(capsys, ["install", "--zip", str(zip_path), "--json", "--yes"])
    assert exit_code == cli.EXIT_OK
    lease = acquire_runtime_package_usage(
        layout=layout,
        package_root=layout.package_root(str(payload["package_id"])),
        lease_token="cli-test",
        blender_pid=os.getpid(),
        process_token=None,
        runtime_id="runtime.cli_test",
    )
    assert lease is not None
    # Break the current package so the repair install actually proceeds (and must refuse).
    layout.ready_path(str(payload["package_id"])).unlink()

    exit_code, payload = _run_json(capsys, ["install", "--zip", str(zip_path), "--json", "--yes"])

    assert exit_code == cli.EXIT_IN_USE
    assert payload["code"] == "in_use"


def test_cli_network_failure_allows_confirmed_offline_install(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    skip_codesign: None,
) -> None:
    layout = _isolated_public_runtime_layout(monkeypatch, tmp_path)

    exit_code, payload = _run_json(
        capsys,
        ["install", "--online", "--manifest-url", "http://127.0.0.1:9/manifest.json", "--json", "--yes"],
    )

    assert exit_code == cli.EXIT_NETWORK
    assert payload["code"] == "network"
    assert not layout.current_pointer_path.is_file()
    valid = _macos_zip(tmp_path)
    assert _run_json(capsys, ["install", "--zip", str(valid), "--yes", "--json"])[0] == cli.EXIT_OK


@pytest.mark.parametrize("answer", ["n", EOFError, KeyboardInterrupt])
def test_cli_declined_confirmation_installs_nothing(
    answer: str | type[BaseException],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _isolated_public_runtime_layout(monkeypatch, tmp_path)
    zip_path = _macos_zip(tmp_path)

    def respond() -> str:
        if isinstance(answer, str):
            return answer
        raise answer

    monkeypatch.setattr("builtins.input", respond)

    exit_code = cli.main(["install", "--zip", str(zip_path), "--json"], launcher=_ThreadWorkerLauncher())
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == cli.EXIT_CANCELLED
    assert payload["code"] == "cancelled"
    assert not (tmp_path / "data").exists()


def test_cli_unsupported_platform_has_structured_result(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _isolated_public_runtime_layout(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "current_compatibility_identity", platform_identity.current_compatibility_identity)
    monkeypatch.setattr(platform_identity, "current_native_bridge_platform", lambda: None)
    exit_code, payload = _run_json(capsys, ["install", "--online", "--yes", "--json"])
    assert (exit_code, payload["code"]) == (cli.EXIT_INSTALL_FAILED, "install_failed")
    assert not (tmp_path / "data").exists()


def _module_install(
    tmp_path: Path, *, confirmed: bool = True, missing_zip: bool = False
) -> subprocess.CompletedProcess[str]:
    zip_path = tmp_path / "invalid.zip"
    if not missing_zip:
        zip_path.write_bytes(b"not a runtime package")
    env = {key: value for key, value in os.environ.items() if not key.startswith("NEXUS_WEB_UI_")}
    for suffix, directory in (("HOME", "home"), ("DATA_DIR", "data"), ("CACHE_DIR", "cache"), ("CONFIG_DIR", "config")):
        env[f"NEXUS_WEB_UI_{suffix}"] = str(tmp_path / directory)
    argv = [sys.executable, "-m", "nexus_web.runtime_downloader", "install", "--zip", str(zip_path), "--json"]
    if confirmed:
        argv.append("--yes")
    return subprocess.run(argv, env=env, input="n\n", capture_output=True, text=True, timeout=30, check=False)


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="CLI supports macOS and Windows")
@pytest.mark.parametrize("missing_zip", [False, True], ids=["create", "preflight"])
@pytest.mark.parametrize("fault", ["readonly", "root_file", "parent_file"])
def test_cli_module_storage_failure(tmp_path: Path, fault: str, missing_zip: bool) -> None:
    jobs = tmp_path / "data/runtime_data/v1/runtime_downloader/jobs"
    blocker = jobs.parent if fault == "parent_file" else jobs
    blocker.parent.mkdir(parents=True)
    if fault == "readonly":
        if os.name == "nt":
            pytest.skip("Windows write denial requires ACL-based acceptance")
        blocker.mkdir()
        blocker.chmod(0o500)
        if os.access(blocker, os.W_OK):
            blocker.chmod(0o700)
            pytest.skip("Current user bypasses directory write permissions")
    else:
        blocker.write_bytes(b"existing blocker must remain unchanged")
    try:
        result = _module_install(tmp_path, missing_zip=missing_zip)
        assert result.returncode == cli.EXIT_INSTALL_FAILED, (result.stdout, result.stderr)
        assert result.stderr == ""
        assert len(result.stdout.splitlines()) == 1
        payload = json.loads(result.stdout)
        assert payload["ok"] is False
        assert payload["code"] == "install_failed"
        expected_message = "安装事务失败，请重试。" if fault == "root_file" else "无法读写安装位置，请检查访问权限。"
        assert payload["message"] == expected_message
        assert not (tmp_path / "home").exists()
        if fault != "readonly":
            assert blocker.read_bytes() == b"existing blocker must remain unchanged"
        else:
            assert list(blocker.iterdir()) == []
    finally:
        if fault == "readonly":
            blocker.chmod(0o700)


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="CLI supports macOS and Windows")
@pytest.mark.parametrize("confirmed", [True, False], ids=["invalid_zip", "cancelled"])
def test_cli_module_normal_storage_controls(tmp_path: Path, confirmed: bool) -> None:
    result = _module_install(tmp_path, confirmed=confirmed)
    assert ("Continue?" in result.stderr) is (not confirmed)
    payload = json.loads(result.stdout)
    assert result.returncode == (cli.EXIT_INVALID_PACKAGE if confirmed else cli.EXIT_CANCELLED)
    assert payload["code"] == ("invalid_package" if confirmed else "cancelled")
    if confirmed:
        assert len(result.stdout.splitlines()) == 1
    else:
        assert not (tmp_path / "data").exists()
    assert not list((tmp_path / "home").rglob("current.json"))


@pytest.mark.parametrize("error_type", [ValueError, RuntimeError])
def test_cli_does_not_hide_unexpected_storage_exception(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, error_type: type[Exception]
) -> None:
    _isolated_public_runtime_layout(monkeypatch, tmp_path)

    def broken_scan(self: cli.DownloaderJobManager) -> None:
        raise error_type("unexpected programming error")

    monkeypatch.setattr(cli.DownloaderJobManager, "scan", broken_scan)
    with pytest.raises(error_type, match="unexpected programming error"):
        cli.main(["install", "--zip", str(tmp_path / "missing.zip"), "--json", "--yes"])


@pytest.mark.parametrize("error_number,reason", [(errno.EACCES, "write"), (errno.ENOSPC, "space")])
def test_cli_storage_failure_uses_existing_classification_and_redaction(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    error_number: int,
    reason: str,
) -> None:
    _isolated_public_runtime_layout(monkeypatch, tmp_path)

    def failed_scan(self: cli.DownloaderJobManager) -> None:
        raise OSError(error_number, "storage failed https://user:secret@example.invalid/path?token=private#fragment")

    monkeypatch.setattr(cli.DownloaderJobManager, "scan", failed_scan)
    exit_code, payload = _run_json(capsys, ["install", "--zip", str(tmp_path / "missing.zip"), "--json", "--yes"])
    assert exit_code == cli.EXIT_INSTALL_FAILED
    assert payload["code"] == "install_failed"
    assert payload["message"] == cli._COPY[reason][0]
    assert "https://example.invalid/path" in str(payload["detail"])
    assert not any(secret in str(payload["detail"]) for secret in ("user", "secret", "private", "fragment"))
