"""Occupancy-protection tests for generated standalone runtime installers."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nexus_web.build_scripts._shared.template_source import load_template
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


def _run_installer(
    script: Path,
    *,
    public_home: Path | str,
    data_dir: Path | str | None = None,
    user_profile: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "NEXUS_WEB_UI_HOME": str(public_home),
        "NEXUS_WEB_UI_INSTALLER_NO_PAUSE": "1",
    }
    if data_dir is None:
        env.pop("NEXUS_WEB_UI_DATA_DIR", None)
    else:
        env["NEXUS_WEB_UI_DATA_DIR"] = str(data_dir)
    if user_profile is not None:
        if sys.platform == "win32":
            env["USERPROFILE"] = str(user_profile)
        else:
            env["HOME"] = str(user_profile)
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


def _assert_install_ok(result: subprocess.CompletedProcess[str]) -> None:
    assert result.returncode == 0, f"returncode={result.returncode}\nstdout={result.stdout}\nstderr={result.stderr}"
    assert result.stderr.strip() == "", f"unexpected stderr on successful install:\n{result.stderr}"


def _link_directory(link_path: Path, target_path: Path) -> None:
    link_path.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        completed = subprocess.run(
            ("cmd.exe", "/c", "mklink", "/J", str(link_path), str(target_path)),
            check=False,
            capture_output=True,
            text=True,
        )
        assert completed.returncode == 0, completed.stderr or completed.stdout
    else:
        os.symlink(target_path, link_path, target_is_directory=True)


def _remove_directory_link(link_path: Path) -> None:
    if sys.platform == "win32":
        link_path.rmdir()
    else:
        link_path.unlink()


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
    token: str | None,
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


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Requires a native installer.")
def test_offline_kit_checks_every_installed_release_before_switch(tmp_path: Path) -> None:
    from nexus_web.build_scripts.macos.package_text import macos_install_command_text
    from nexus_web.build_scripts.windows.package_text import windows_install_bat_text
    from nexus_web.runtime.availability.package.install import public_runtime_layout
    from nexus_web.runtime.availability.package.metadata import runtime_release_relative_path
    from qa.tests.runtime._runtime_fixtures import _repair_archive

    windows = sys.platform == "win32"
    layout = public_runtime_layout("windows", "x64") if windows else public_runtime_layout("macos", "arm64")
    public_home = tmp_path / "public"
    pointer = public_home / "runtime" / "packages" / f"{layout.platform_name}-{layout.arch}" / "v1" / "current.json"

    def install(label: str, version: str | None) -> subprocess.CompletedProcess[str]:
        source = tmp_path / label
        _repair_archive(source, layout, version)
        (source / layout.package_leaf_name / "content.dat").write_bytes(b"original")
        script = source / ("install.bat" if windows else "install.command")
        build_package._write_text_file(script, windows_install_bat_text() if windows else macos_install_command_text())
        return _run_installer(script, public_home=public_home, data_dir=tmp_path / "data")

    _assert_install_ok(install("first", "0.2.9"))
    _assert_install_ok(install("upgrade", "0.2.10"))
    versions = pointer.parent / "versions"
    installed = versions / json.loads(pointer.read_bytes())["package_id"]
    before = pointer.read_bytes()
    unknown = versions / "unrecognized"
    unknown.mkdir()
    assert install("unknown-entry", "0.2.11").returncode != 0
    assert pointer.read_bytes() == before and unknown.is_dir() and installed.is_dir()
    unknown.rmdir()

    pointer.write_bytes(b"unreadable")
    for label, version in (("older", "0.2.9"), ("unnumbered", None), ("same", "0.2.10")):
        assert install(label, version).returncode != 0
        assert pointer.read_bytes() == b"unreadable" and list(versions.iterdir()) == [installed]

    # The old installer can leave either state if the process stops before publishing current.json.
    pointer.unlink()
    retry = tmp_path / "upgrade" / ("install.bat" if windows else "install.command")
    candidate = tmp_path / "upgrade" / layout.package_leaf_name / "content.dat"
    for has_ready in (True, False):
        if not has_ready:
            (installed / "ready.json").unlink()
            (installed / ".ready.json.tmp.123.01234567").write_bytes(b"{")
        unrelated = installed / "personal.txt"
        unrelated.write_bytes(b"keep")
        assert _run_installer(retry, public_home=public_home, data_dir=tmp_path / "data").returncode != 0
        assert not pointer.exists() and unrelated.read_bytes() == b"keep"
        unrelated.unlink()
        changed = installed / layout.package_leaf_name / candidate.name
        changed.write_bytes(b"modified")
        assert _run_installer(retry, public_home=public_home, data_dir=tmp_path / "data").returncode != 0
        assert not pointer.exists() and changed.read_bytes() == b"modified"
        changed.write_bytes(candidate.read_bytes())
        _assert_install_ok(_run_installer(retry, public_home=public_home, data_dir=tmp_path / "data"))
        assert not installed.exists()
        installed = versions / json.loads(pointer.read_bytes())["package_id"]
        assert list(versions.iterdir()) == [installed] and (installed / "ready.json").is_file()
        pointer.unlink()

    pointer.write_bytes(b"unreadable")
    release = installed / layout.package_leaf_name / runtime_release_relative_path(layout.platform_name)
    release.write_bytes(b"damaged")
    assert install("damaged", "0.2.11").returncode != 0
    assert release.read_bytes() == b"damaged" and pointer.read_bytes() == b"unreadable"


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_protects_live_usage_lock_and_allows_retry_after_release(tmp_path: Path) -> None:
    script, rel_root, prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    first = _run_installer(script, public_home=public_home)
    _assert_install_ok(first)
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
    _assert_install_ok(retried)
    second_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    assert second_id != first_id
    assert not first_dir.exists()
    assert not extra_dir.exists()


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
@pytest.mark.parametrize("saved_token", ("legacy-token-12345", None))
def test_standalone_installer_ignores_stale_empty_lease_and_blocks_live_legacy_helper(
    tmp_path: Path, saved_token: str | None
) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    _assert_install_ok(_run_installer(script, public_home=public_home))
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]

    # Unlocked stale lease file left behind after a crashed process must allow install.
    stale_lock = runtime_root / "usage" / first_id / "stale.lock"
    stale_lock.parent.mkdir(parents=True, exist_ok=True)
    stale_lock.write_text("", encoding="utf-8")
    _assert_install_ok(_run_installer(script, public_home=public_home))
    second_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    assert second_id != first_id

    # A provably live legacy helper recorded in helper-state.json must block install.
    token = "legacy-token-12345"
    stub = _spawn_legacy_helper_stub(token)
    try:
        _write_helper_state(public_home, pid=stub.pid, token=saved_token)
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == second_id
        assert (runtime_root / "versions" / second_id).is_dir()
    finally:
        _release_child(stub)

    # Once the legacy helper exits, installation succeeds even though helper-state.json remains on disk.
    _assert_install_ok(_run_installer(script, public_home=public_home))
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != second_id


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_fails_closed_when_usage_state_unreadable_or_transaction_held(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    _assert_install_ok(_run_installer(script, public_home=public_home))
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
    _assert_install_ok(_run_installer(script, public_home=public_home))
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != first_id


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_blocks_pending_transactions_and_held_install_lock(tmp_path: Path) -> None:
    script, rel_root, prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    _assert_install_ok(_run_installer(script, public_home=public_home))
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

    _assert_install_ok(_run_installer(script, public_home=public_home))
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != first_id
    assert not extra_dir.exists()


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_handles_pid_reuse_metadata_and_unreadable_entries(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    _assert_install_ok(_run_installer(script, public_home=public_home))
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

    _assert_install_ok(_run_installer(script, public_home=public_home))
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
    _assert_install_ok(final)
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != second_id


def test_standalone_installer_templates_have_no_utf8_bom(tmp_path: Path) -> None:
    bom_template = tmp_path / "bom.ps1"
    bom_template.write_bytes(b"\xef\xbb\xbf$ErrorActionPreference = 'Stop'\n")
    with pytest.raises(ValueError, match="UTF-8 BOM"):
        load_template(tmp_path, "bom.ps1")

    from nexus_web.build_scripts.macos.package_text import macos_install_command_text
    from nexus_web.build_scripts.windows.package_text import windows_install_bat_text

    for rendered in (macos_install_command_text(), windows_install_bat_text()):
        assert "\ufeff" not in rendered


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_blocks_corrupt_legacy_state_and_allows_after_removal(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    _assert_install_ok(_run_installer(script, public_home=public_home))
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    first_dir = runtime_root / "versions" / first_id

    state_path = (
        public_home
        / "runtime_data"
        / "v1"
        / "processes"
        / "legacy_corrupt"
        / "helpers"
        / "shared"
        / "state"
        / "helper-state.json"
    )
    state_path.parent.mkdir(parents=True, exist_ok=True)
    for corrupt_content in (
        "{not valid json",
        "{}",
        '[{"runtime_id":"r","helper_pid":2147483647,"host_pid":1,"executable":"x","process_token":"old"}]',
        '{"runtime_id": "r", "helper_pid": 0, "host_pid": 1}',
    ):
        state_path.write_text(corrupt_content, encoding="utf-8")
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
        assert first_dir.is_dir()

    # Invalid bytes inside otherwise valid JSON must never become a different executable.
    state_path.write_bytes(
        json.dumps(
            {"runtime_id": "r", "helper_pid": 1, "host_pid": 1, "process_token": "old", "executable": "bad-byte"}
        )
        .encode()
        .replace(b"bad-byte", b"bad-\xff")
    )
    for invalid_directory in (False, True):
        if invalid_directory:
            state_path.unlink()
            state_path.mkdir()
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert "正在使用" in blocked.stderr + blocked.stdout
        assert "Traceback" not in blocked.stderr
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
        assert first_dir.is_dir()

    state_path.rmdir()
    # A valid log archive cannot by itself keep an idle runtime busy.
    archive = state_path.parents[1] / "logs" / Path(*(["archive"] * 15))
    archive.mkdir(parents=True)
    log = archive / "helper.log"
    log.write_text("old log", encoding="utf-8")
    if sys.platform != "win32":
        (archive / "latest.log").symlink_to(log)
    _assert_install_ok(_run_installer(script, public_home=public_home))
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != first_id


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_inspects_linked_legacy_state_dirs_and_blocks_broken_or_cyclic(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    public_home = tmp_path / "public-home"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    _assert_install_ok(_run_installer(script, public_home=public_home))
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]

    moved_state = tmp_path / "moved_external_state"
    moved_state.mkdir(parents=True)
    linked_state = public_home / "runtime_data" / "v1" / "processes" / "legacy_linked" / "helpers" / "shared" / "state"
    _link_directory(linked_state, moved_state)

    token = "linked-legacy-token-999"
    stub = _spawn_legacy_helper_stub(token)
    try:
        (moved_state / "helper-state.json").write_text(
            json.dumps(
                {
                    "runtime_id": "web_runtime_legacy",
                    "process_token": token,
                    "helper_pid": stub.pid,
                    "helper_process_group": None,
                    "host_pid": os.getpid(),
                    "executable": sys.executable,
                }
            ),
            encoding="utf-8",
        )
        blocked = _run_installer(script, public_home=public_home)
        assert blocked.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
    finally:
        _release_child(stub)

    # Once helper exits, valid linked state directory proves dead and allows install.
    _assert_install_ok(_run_installer(script, public_home=public_home))
    second_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]
    assert second_id != first_id

    # Broken link target must fail closed.
    (moved_state / "helper-state.json").unlink()
    moved_state.rmdir()
    broken = _run_installer(script, public_home=public_home)
    assert broken.returncode != 0
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == second_id
    _remove_directory_link(linked_state)

    # Cyclic directory link must fail closed.
    loop_target = public_home / "runtime_data" / "v1" / "processes" / "legacy_linked"
    loop_link = loop_target / "helpers" / "loop"
    _link_directory(loop_link, loop_target)
    try:
        cyclic = _run_installer(script, public_home=public_home)
        assert cyclic.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == second_id
    finally:
        _remove_directory_link(loop_link)

    broken_parent = tmp_path / "relocated-data"
    target = tmp_path / "removed-data"
    target.mkdir()
    _link_directory(broken_parent, target)
    target.rmdir()
    try:
        blocked = _run_installer(script, public_home=public_home, data_dir=broken_parent)
        assert blocked.returncode != 0
        assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == second_id
    finally:
        _remove_directory_link(broken_parent)

    _assert_install_ok(_run_installer(script, public_home=public_home))
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != second_id


@pytest.mark.skipif(sys.platform not in {"darwin", "win32"}, reason="Standalone installers target macOS and Windows.")
def test_standalone_installer_expands_tilde_in_custom_data_dir_and_home(tmp_path: Path) -> None:
    script, rel_root, _prefix = _build_platform_installer(tmp_path)
    fake_profile = tmp_path / "user-profile"
    public_home = fake_profile / "nexus-home"
    custom_data = fake_profile / "custom-data"
    runtime_root = public_home / rel_root
    current_pointer = runtime_root / "current.json"

    _assert_install_ok(_run_installer(script, public_home="~/nexus-home", user_profile=fake_profile))
    first_id = json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"]

    token = "tilde-legacy-token-777"
    stub = _spawn_legacy_helper_stub(token)
    try:
        _write_helper_state(custom_data, pid=stub.pid, token=token)
        data_variants: tuple[str, ...] = (
            (str(custom_data), "~/custom-data", r"~\custom-data")
            if sys.platform == "win32"
            else (str(custom_data), "~/custom-data")
        )
        for data_value in data_variants:
            blocked = _run_installer(
                script,
                public_home="~/nexus-home",
                data_dir=data_value,
                user_profile=fake_profile,
            )
            assert blocked.returncode != 0, f"failed to block for NEXUS_WEB_UI_DATA_DIR={data_value!r}"
            assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] == first_id
    finally:
        _release_child(stub)

    _assert_install_ok(
        _run_installer(script, public_home="~/nexus-home", data_dir="~/custom-data", user_profile=fake_profile)
    )
    assert json.loads(current_pointer.read_text(encoding="utf-8"))["package_id"] != first_id
