from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from nexus_web.cef import process_control
from nexus_web.cef.helper_state import HelperStateIdentity, PersistedHelperIdentity, write_helper_state
from nexus_web.identity.paths import WebDataScope, runtime_helper_data_paths_for_scope
from nexus_web.runtime.availability.package import public_runtime, usage_probe
from nexus_web.runtime.availability.package.file_lock import SystemFileLock
from nexus_web.runtime.availability.package.install import public_runtime_layout
from nexus_web.runtime.availability.package.usage import (
    USAGE_DIR_NAME,
    UsagePackageConflictError,
    acquire_runtime_package_usage,
    legacy_helper_state_in_use,
    runtime_package_in_use,
)

_PACKAGE_ID = "nexus-web-ui-runtime-macos-arm64-test-20260630T080000Z-usage01"


def _layout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> public_runtime.PublicRuntimePackageLayout:
    monkeypatch.setattr(public_runtime, "user_web_runtime_root", lambda: tmp_path / "home")
    layout = public_runtime_layout("macos", "arm64")
    layout.package_root(_PACKAGE_ID).mkdir(parents=True)
    public_runtime.write_ready_sentinel(layout, _PACKAGE_ID)
    public_runtime.write_current_pointer(layout, _PACKAGE_ID)
    return layout


def test_usage_lease_roundtrip_and_diagnostics(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)

    lease = acquire_runtime_package_usage(
        layout=layout,
        package_root=layout.package_root(_PACKAGE_ID),
        lease_token="0123456789abcdef",
        blender_pid=os.getpid(),
        process_token="token-1",
        runtime_id="runtime.main",
    )

    assert lease is not None
    assert lease.held
    assert lease.package_id == _PACKAGE_ID
    lock_path = layout.root / USAGE_DIR_NAME / _PACKAGE_ID / "0123456789abcdef.lock"
    assert runtime_package_in_use(layout) is True
    lease.release()
    assert not lease.held
    payload = json.loads(lock_path.read_text(encoding="utf-8"))
    assert payload["pid"] == os.getpid()
    assert payload["process_token"] == "token-1"
    assert payload["runtime_id"] == "runtime.main"
    assert runtime_package_in_use(layout) is False


def test_usage_lease_returns_none_while_install_lock_is_held(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)

    with SystemFileLock(layout.lock_path):
        lease = acquire_runtime_package_usage(
            layout=layout,
            package_root=layout.package_root(_PACKAGE_ID),
            lease_token="0123456789abcdef",
            blender_pid=os.getpid(),
            process_token=None,
            runtime_id="runtime.main",
        )

    assert lease is None


def test_usage_lease_rejects_changed_current_package(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)

    with pytest.raises(UsagePackageConflictError, match="changed"):
        acquire_runtime_package_usage(
            layout=layout,
            package_root=tmp_path / "elsewhere" / "NexusWebUIRuntime.app",
            lease_token="0123456789abcdef",
            blender_pid=os.getpid(),
            process_token=None,
            runtime_id="runtime.main",
        )


def test_runtime_package_in_use_covers_any_package_lease(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    other_package = "nexus-web-ui-runtime-macos-arm64-test-20260630T070000Z-usage02"
    lease_path = layout.root / USAGE_DIR_NAME / other_package / "ffeeddccbbaa9988.lock"
    lease_path.parent.mkdir(parents=True)

    holder = SystemFileLock(lease_path)
    holder.acquire()
    try:
        assert runtime_package_in_use(layout) is True
    finally:
        holder.release()
    assert runtime_package_in_use(layout) is False


def test_invalid_lease_locations_block_but_regular_metadata_is_harmless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    layout = _layout(monkeypatch, tmp_path)
    usage_root = layout.root / USAGE_DIR_NAME
    usage_root.mkdir()
    (usage_root / ".DS_Store").touch()
    assert not runtime_package_in_use(layout)
    wrong_type = usage_root / _PACKAGE_ID / "active.lock"
    wrong_type.mkdir(parents=True)
    assert runtime_package_in_use(layout)
    wrong_type.rmdir()
    assert not runtime_package_in_use(layout)
    if sys.platform != "win32":
        (usage_root / "relocated").symlink_to(tmp_path, target_is_directory=True)
        assert runtime_package_in_use(layout)


def _live_token_process() -> tuple[subprocess.Popen[str], str]:
    token = f"token-{os.getpid()}"
    process = subprocess.Popen(
        (sys.executable, "-c", "import time; time.sleep(30)", f"--nexus-web-ui-process-token={token}"),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    return process, token


@pytest.mark.parametrize("tokenless", (False, True))
def test_legacy_helper_state_scan_requires_proven_live_process(
    tokenless: bool,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(tmp_path / "data"))
    scope = WebDataScope(runtime_id="old/scopes/runtime.legacy", helper_key="team/shared")
    helper_paths = runtime_helper_data_paths_for_scope(scope)
    helper_paths.state_dir.mkdir(parents=True, exist_ok=True)

    write_helper_state(
        helper_paths,
        HelperStateIdentity(
            runtime_id="runtime.legacy",
            helper_pid=2**22 + 12345,
            helper_process_group=None,
            host_pid=os.getpid(),
            executable=Path(sys.executable),
            process_token="stale-token",
        ),
    )
    assert legacy_helper_state_in_use() is False

    process, token = _live_token_process()
    try:
        write_helper_state(
            helper_paths,
            HelperStateIdentity(
                runtime_id="runtime.legacy",
                helper_pid=process.pid,
                helper_process_group=None,
                host_pid=os.getpid(),
                executable=Path(sys.executable),
                process_token=None if tokenless else token,
            ),
        )
        deadline = time.monotonic() + 5
        while not legacy_helper_state_in_use() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert legacy_helper_state_in_use() is True

        def unavailable_command(_pid: int) -> None:
            return None

        with monkeypatch.context() as patch:
            patch.setattr(process_control, "_process_command_line", unavailable_command)
            assert legacy_helper_state_in_use() is True
            identity = PersistedHelperIdentity("runtime.legacy", token, process.pid, None, os.getpid(), sys.executable)
            assert process_control.state_process_is_alive(identity) is False
    finally:
        process.kill()
        process.wait()
    deadline = time.monotonic() + 5
    while legacy_helper_state_in_use() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert legacy_helper_state_in_use() is False


def test_legacy_helper_state_scan_fails_closed_on_corrupt_and_inspects_linked_dirs(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    data_root = tmp_path / "data"
    monkeypatch.setenv("NEXUS_WEB_UI_DATA_DIR", str(data_root))
    scope = WebDataScope(runtime_id="runtime.legacy")
    helper_paths = runtime_helper_data_paths_for_scope(scope)
    helper_paths.state_dir.mkdir(parents=True, exist_ok=True)
    state_file = helper_paths.state_dir / "helper-state.json"

    state_file.write_text("{corrupt", encoding="utf-8")
    assert legacy_helper_state_in_use() is True
    state_file.unlink()
    assert legacy_helper_state_in_use() is False

    state_file.mkdir()
    assert legacy_helper_state_in_use() is True
    state_file.rmdir()
    archive = helper_paths.logs_dir.joinpath(*(["archive"] * 15))
    archive.mkdir(parents=True)
    log = archive / "helper.log"
    log.touch()
    if sys.platform != "win32":
        (archive / "latest.log").symlink_to(log)
    assert legacy_helper_state_in_use() is False

    moved_state = tmp_path / "moved_state"
    moved_state.mkdir()
    helper_paths.state_dir.rmdir()
    if sys.platform == "win32":
        subprocess.run(
            ("cmd.exe", "/c", "mklink", "/J", str(helper_paths.state_dir), str(moved_state)),
            check=True,
            capture_output=True,
        )
    else:
        os.symlink(moved_state, helper_paths.state_dir, target_is_directory=True)

    process, token = _live_token_process()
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
        assert legacy_helper_state_in_use() is True
    finally:
        process.kill()
        process.wait()
    assert legacy_helper_state_in_use() is False

    (moved_state / "helper-state.json").unlink()
    moved_state.rmdir()
    assert legacy_helper_state_in_use() is True


def test_legacy_directory_aliases_preserve_state_context_and_share_one_probe(tmp_path: Path) -> None:
    helpers = tmp_path / "runtimes" / "r" / "helpers"
    target = tmp_path / "relocated"
    target.mkdir()
    record = target / "helper-state.json"
    record.touch()
    for namespace, name in (("one", "state"), ("two", "state"), ("three", "logs")):
        parent = helpers / namespace
        parent.mkdir(parents=True)
        alias = parent / name
        if sys.platform == "win32":
            subprocess.run(("cmd.exe", "/c", "mklink", "/J", str(alias), str(target)), check=True, capture_output=True)
        else:
            alias.symlink_to(target, target_is_directory=True)

    inspected: list[Path] = []

    def inspect(path: Path) -> bool:
        inspected.append(path.resolve())
        return False

    assert not usage_probe.legacy_records_in_use(tmp_path, record.name, inspect)
    assert inspected == [record.resolve()]
