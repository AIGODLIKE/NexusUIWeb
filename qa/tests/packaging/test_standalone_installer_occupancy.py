"""Occupancy-protection tests for generated standalone runtime installers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nexus_web.build_scripts.delivery import build_package
from nexus_web.identity.runtime import MACOS_RUNTIME_APP_NAME, WINDOWS_RUNTIME_DIR_NAME
from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from qa.tests.packaging.test_internal_test_package import (
    _write_fake_macos_runtime_app,
    _write_fake_windows_runtime_dir,
)

pytestmark = pytest.mark.usefixtures("runtime_source_archives")


@pytest.fixture(autouse=True)
def fixture_native_source(monkeypatch: pytest.MonkeyPatch) -> None:
    from nexus_web.build_scripts.macos import build_proof

    def accept_fixture_source(_app: Path, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(build_proof, "validate_macos_proof_source", accept_fixture_source)


_CHILD_LOCK_HOLDER = """
import pathlib, sys
from nexus_web.runtime.availability.package.file_lock import SystemFileLock

lock = SystemFileLock(pathlib.Path(sys.argv[1]), write_diagnostics=False)
if not lock.acquire(blocking=False):
    raise SystemExit(2)
sys.stdout.write("LOCKED\\n")
sys.stdout.flush()
sys.stdin.readline()
lock.release()
"""


def _run_installer(script: Path, *, public_home: Path) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "NEXUS_WEB_UI_HOME": str(public_home),
        "NEXUS_WEB_UI_INSTALLER_NO_PAUSE": "1",
    }
    env.pop("NEXUS_WEB_UI_DATA_DIR", None)
    command = ("cmd.exe", "/c", str(script)) if sys.platform == "win32" else ("zsh", str(script))
    return subprocess.run(
        command,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=30,
    )


def _hold_lock_in_child(lock_path: Path) -> subprocess.Popen[str]:
    proc = subprocess.Popen(
        (sys.executable, "-c", _CHILD_LOCK_HOLDER, str(lock_path)),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    ready = proc.stdout.readline().strip()
    if ready != "LOCKED":
        stderr = proc.stderr.read() if proc.stderr is not None else ""
        proc.kill()
        raise AssertionError(f"lock holder failed: {ready!r} stderr={stderr!r}")
    return proc


def _release_child(proc: subprocess.Popen[str]) -> None:
    if proc.stdin is not None:
        proc.stdin.write("\n")
        proc.stdin.flush()
        proc.stdin.close()
    proc.wait(timeout=5)


def _spawn_legacy_helper_stub(token: str) -> subprocess.Popen[str]:
    script = "import sys; sys.stdout.write('READY\\n'); sys.stdout.flush(); sys.stdin.readline()"
    proc = subprocess.Popen(
        (sys.executable, "-c", script, f"--nexus-web-ui-process-token={token}"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None
    assert proc.stdout.readline().strip() == "READY"
    return proc


def _write_helper_state(
    public_home: Path,
    *,
    pid: int,
    token: str,
    executable: str | None = None,
) -> Path:
    state_path = (
        public_home
        / "runtime_data"
        / "v1"
        / "processes"
        / "legacy_proc"
        / "helpers"
        / "shared"
        / "state"
        / "helper-state.json"
    )
    state_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "runtime_id": "web_runtime_legacy",
        "process_token": token,
        "helper_pid": pid,
        "helper_process_group": None,
        "host_pid": os.getpid(),
        "executable": sys.executable if executable is None else executable,
    }
    state_path.write_text(json.dumps(payload), encoding="utf-8")
    return state_path


def _build_platform_installer(tmp_path: Path) -> tuple[Path, Path, str]:
    if sys.platform == "darwin":
        runtime_app = tmp_path / MACOS_RUNTIME_APP_NAME
        _write_fake_macos_runtime_app(runtime_app)
        result = build_package.build_macos_internal_test_package(
            output_root=tmp_path / "out",
            runtime_package_root=runtime_app,
        )
        return result.install_script_path, Path("runtime/packages/macos-arm64/v1"), "nexus-web-ui-runtime-macos-arm64-"
    runtime_dir = tmp_path / WINDOWS_RUNTIME_DIR_NAME
    _write_fake_windows_runtime_dir(runtime_dir)
    result = build_package.build_windows_internal_test_package(
        output_root=tmp_path / "out",
        runtime_package_root=runtime_dir,
    )
    return result.install_script_path, Path("runtime/packages/windows-x64/v1"), "nexus-web-ui-runtime-windows-x64-"


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_protects_live_usage_lock_and_allows_retry_after_release(tmp_path: Path) -> None:
    script, rel_root, prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    first = _run_installer(script, public_home=public_home)
    assert first.returncode == 0, first.stderr
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    first_dir = runtime_root / "versions" / first_id

    # Seed an extra inactive version dir to ensure pre-install pruning (macOS) does not run while in use.
    extra_dir = runtime_root / "versions" / f"{prefix}extra-old"
    extra_dir.mkdir(parents=True)
    (extra_dir / "marker.txt").write_text("keep", encoding="utf-8")

    lease_lock = runtime_root / "usage" / first_id / "lease-other-blender.lock"
    holder = _hold_lock_in_child(lease_lock)
    try:
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert "正在使用" in (blocked.stderr + blocked.stdout)
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
        assert first_dir.is_dir()
        assert (extra_dir / "marker.txt").read_text(encoding="utf-8") == "keep"
    finally:
        _release_child(holder)

    # After release, the stale empty/unlocked lease file must not block installation.
    assert lease_lock.is_file()
    retried = _run_installer(script, public_home=public_home)
    assert retried.returncode == 0, retried.stderr
    second_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    assert second_id != first_id
    assert not first_dir.exists()
    assert not extra_dir.exists()


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_ignores_stale_empty_lease_and_blocks_live_legacy_helper(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    first = _run_installer(script, public_home=public_home)
    assert first.returncode == 0, first.stderr
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]

    # Unlocked stale lease file left behind after a crashed process must allow install.
    stale_lock = runtime_root / "usage" / first_id / "stale.lock"
    stale_lock.parent.mkdir(parents=True, exist_ok=True)
    stale_lock.write_text("", encoding="utf-8")
    after_stale = _run_installer(script, public_home=public_home)
    assert after_stale.returncode == 0, after_stale.stderr
    second_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    assert second_id != first_id

    # A provably live legacy helper recorded in helper-state.json must block install.
    token = "legacy-token-12345"
    stub = _spawn_legacy_helper_stub(token)
    try:
        _write_helper_state(public_home, pid=stub.pid, token=token)
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == second_id
        assert (runtime_root / "versions" / second_id).is_dir()
    finally:
        _release_child(stub)

    # Once the legacy helper exits, installation succeeds even though helper-state.json remains on disk.
    after_exit = _run_installer(script, public_home=public_home)
    assert after_exit.returncode == 0, after_exit.stderr
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != second_id


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_fails_closed_when_usage_state_unreadable_or_transaction_held(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    first = _run_installer(script, public_home=public_home)
    assert first.returncode == 0, first.stderr
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]

    # Case 1: transaction.lock held by another coordinator blocks install.
    tx_lock = runtime_root / "transaction.lock"
    holder = _hold_lock_in_child(tx_lock)
    try:
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
    finally:
        _release_child(holder)

    # Case 2: usage entry replaced with a regular file cannot be safely inspected -> fail closed.
    usage_entry = runtime_root / "usage"
    usage_entry.write_text("not-a-directory", encoding="utf-8")
    unreadable = _run_installer(script, public_home=public_home)
    assert unreadable.returncode != 0
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
    assert (runtime_root / "versions" / first_id).is_dir()

    # After removing the corrupt non-directory marker, install succeeds.
    usage_entry.unlink()
    lock_check = SystemFileLock(tx_lock, write_diagnostics=False)
    assert lock_check.acquire(blocking=False)
    lock_check.release()
    recovered = _run_installer(script, public_home=public_home)
    assert recovered.returncode == 0, recovered.stderr
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != first_id


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_blocks_pending_transactions_and_held_install_lock(tmp_path: Path) -> None:
    script, rel_root, prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    first = _run_installer(script, public_home=public_home)
    assert first.returncode == 0, first.stderr
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]

    extra_dir = runtime_root / "versions" / f"{prefix}rollback-keep"
    extra_dir.mkdir(parents=True)
    (extra_dir / "marker.txt").write_text("rollback", encoding="utf-8")

    # Pending update/install markers from the built-in downloader must block without deleting rollback dirs.
    for marker_name in ("update_pending.json", "install_pending.json"):
        marker = runtime_root / marker_name
        marker.write_text('{"schema_version": 1}\n', encoding="utf-8")
        try:
            blocked = _run_installer(script, public_home=public_home)
            assert blocked.returncode != 0
            assert "未完成" in (blocked.stderr + blocked.stdout)
            assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
            assert (extra_dir / "marker.txt").read_text(encoding="utf-8") == "rollback"
        finally:
            marker.unlink()

    # Held install.lock must fail fast (non-blocking) and preserve existing state.
    install_lock = runtime_root / "install.lock"
    holder = _hold_lock_in_child(install_lock)
    try:
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert "正在使用" in (blocked.stderr + blocked.stdout)
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
        assert (extra_dir / "marker.txt").read_text(encoding="utf-8") == "rollback"
    finally:
        _release_child(holder)

    recovered = _run_installer(script, public_home=public_home)
    assert recovered.returncode == 0, recovered.stderr
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != first_id
    assert not extra_dir.exists()


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_handles_pid_reuse_metadata_and_unreadable_entries(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    first = _run_installer(script, public_home=public_home)
    assert first.returncode == 0, first.stderr
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]

    # Reused PID pointing to an unrelated live system/current process must not permanently block installation.
    reused_pid = 4 if sys.platform == "win32" else 1
    fake_exe = (
        r"C:\Program Files\Fake\NexusWebUIRuntime.exe"
        if sys.platform == "win32"
        else "/Applications/Fake/NexusWebUIRuntime"
    )
    state_path = _write_helper_state(public_home, pid=reused_pid, token="stale-reused-pid", executable=fake_exe)
    usage_root = runtime_root / "usage"
    usage_root.mkdir(parents=True, exist_ok=True)
    (usage_root / ".DS_Store").write_bytes(b"meta")

    reused_result = _run_installer(script, public_home=public_home)
    assert reused_result.returncode == 0, reused_result.stderr
    second_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    assert second_id != first_id

    # Unexpected non-directory entry under usage/ must fail closed.
    unexpected = usage_root / "stray.txt"
    unexpected.write_text("unexpected", encoding="utf-8")
    try:
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == second_id
    finally:
        unexpected.unlink()

    if sys.platform == "darwin" and os.geteuid() != 0:
        # Unreadable helper-state.json must fail closed rather than silently assuming dead.
        state_path.chmod(0o000)
        try:
            blocked = _run_installer(script, public_home=public_home)
            assert blocked.returncode != 0
            assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == second_id
        finally:
            state_path.chmod(0o600)

    state_path.unlink()
    final = _run_installer(script, public_home=public_home)
    assert final.returncode == 0, final.stderr
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != second_id
