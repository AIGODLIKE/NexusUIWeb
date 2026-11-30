"""Unit tests for stale helper-process and runtime-data cleanup.

This logic decides whether a helper process is killed and whether runtime data
is deleted, so a wrong branch either orphans a live helper or wipes an active
runtime. Every test pins the PID-liveness oracle and any signalling/termination
call through ``monkeypatch`` so nothing here ever touches a real process; the
filesystem side runs entirely under ``tmp_path``.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import time
from collections.abc import Callable
from dataclasses import fields
from pathlib import Path
from typing import Any, cast

import pytest

from nexus_web.cef import helper_state, orphans, process_control
from nexus_web.identity.paths import WebHelperDataPaths

_HELPER_STATE_FILE = helper_state.HELPER_STATE_FILE
_TEST_SIGKILL = 9


def _redirect_runtime_roots(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[Path, Path]:
    """Point the data and cache roots at ``tmp_path`` for the module under test."""

    data_root = tmp_path / "data"
    cache_root = tmp_path / "cache"

    def _data_root() -> Path:
        return data_root

    def _cache_root() -> Path:
        return cache_root

    monkeypatch.setattr(orphans, "runtime_data_root", _data_root)
    monkeypatch.setattr(orphans, "runtime_cache_root", _cache_root)
    return data_root, cache_root


def _pin_pid_liveness(monkeypatch: pytest.MonkeyPatch, oracle: Callable[[int], bool]) -> None:
    """Replace the real PID-liveness probe with a deterministic oracle."""

    monkeypatch.setattr(process_control, "pid_is_alive", oracle)


def _stub_stop_state_process(monkeypatch: pytest.MonkeyPatch, *, result: bool) -> list[int]:
    """Record helper pids passed to ``stop_state_process`` and force ``result``."""

    stopped: list[int] = []

    def _stop(
        helper_paths: WebHelperDataPaths,
        state: helper_state.PersistedHelperIdentity,
        *,
        dry_run: bool,
    ) -> bool:
        stopped.append(state.helper_pid)
        return result

    monkeypatch.setattr(process_control, "stop_state_process", _stop)
    return stopped


def _write_state(
    state_path: Path,
    *,
    runtime_id: str = "rt-1",
    helper_pid: int = 4321,
    host_pid: int = 1234,
    process_token: str | None = None,
    helper_process_group: int | None = None,
    executable: str = "/opt/helper/Runtime Helper",
    extra: dict[str, Any] | None = None,
) -> None:
    """Write a well-formed helper-state JSON file at ``state_path``."""

    identity = helper_state.PersistedHelperIdentity(
        runtime_id=runtime_id,
        process_token=process_token,
        helper_pid=helper_pid,
        helper_process_group=helper_process_group,
        host_pid=host_pid,
        executable=executable,
    )
    payload: dict[str, Any] = helper_state._persisted_helper_identity_payload(identity)
    if extra is not None:
        payload.update(extra)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")


def _runtime_state_path(data_root: Path, runtime_dir_name: str, helper_key: str = "shared") -> Path:
    """Return the helper-state path inside a ``runtimes/`` runtime directory."""

    return data_root / "runtimes" / runtime_dir_name / "helpers" / helper_key / "state" / _HELPER_STATE_FILE


def _make_helper_paths(state_path: Path) -> WebHelperDataPaths:
    helper_root = state_path.parent.parent
    return WebHelperDataPaths(
        root=helper_root,
        control_dir=helper_root / "control",
        state_dir=helper_root / "state",
        logs_dir=helper_root / "logs",
        crash_dumps_dir=helper_root / "crash_dumps",
        cef_root_dir=helper_root / "cef_root",
    )


# --------------------------------------------------------------------------- #
# Pure helpers: JSON guards and state parsing.
# --------------------------------------------------------------------------- #


def test_process_group_helpers_probe_and_signal_the_exact_group(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[int, int]] = []

    def record_signal(process_group_id: int, signal_number: int) -> None:
        calls.append((process_group_id, signal_number))

    monkeypatch.setattr(process_control, "is_posix", lambda: True)
    monkeypatch.setattr(process_control, "_posix_killpg", record_signal)

    assert process_control.process_group_is_alive(81)
    assert process_control.signal_process_group(81, signal_number=9)
    assert calls == [(81, 0), (81, 9)]


def test_process_group_probe_requires_process_lookup_failure_to_prove_exit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing_group(process_group_id: int, signal_number: int) -> None:
        del process_group_id, signal_number
        raise ProcessLookupError

    monkeypatch.setattr(process_control, "is_posix", lambda: True)
    monkeypatch.setattr(process_control, "_posix_killpg", missing_group)

    assert not process_control.process_group_is_alive(81)


def test_process_group_probe_treats_unknown_os_error_as_still_alive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def denied_group(process_group_id: int, signal_number: int) -> None:
        del process_group_id, signal_number
        raise PermissionError("group probe denied")

    monkeypatch.setattr(process_control, "is_posix", lambda: True)
    monkeypatch.setattr(process_control, "_posix_killpg", denied_group)

    assert process_control.process_group_is_alive(81)


def test_windows_process_tree_force_stop_requires_successful_taskkill(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    return_codes = iter((1, 0))
    commands: list[tuple[str, ...]] = []

    def run(command: tuple[str, ...], **kwargs: object) -> subprocess.CompletedProcess[str]:
        assert kwargs["timeout"] == 3.0
        commands.append(command)
        return subprocess.CompletedProcess(command, returncode=next(return_codes), stdout="", stderr="")

    monkeypatch.setattr(process_control, "is_windows", lambda: True)
    monkeypatch.setattr(process_control.subprocess, "run", run)

    assert not process_control.force_terminate_windows_process_tree(4321)
    assert process_control.force_terminate_windows_process_tree(4321)
    assert commands == [
        ("taskkill", "/PID", "4321", "/T", "/F"),
        ("taskkill", "/PID", "4321", "/T", "/F"),
    ]


def test_read_helper_state_round_trips_full_payload(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(
        state_path,
        runtime_id="rt-7",
        helper_pid=10,
        host_pid=20,
        process_token="tok",
        helper_process_group=99,
    )
    helper_paths = _make_helper_paths(state_path)

    state = helper_state.read_helper_state(helper_paths)

    assert state is not None
    assert state.runtime_id == "rt-7"
    assert state.helper_pid == 10
    assert state.host_pid == 20
    assert state.process_token == "tok"
    assert state.helper_process_group == 99


def test_write_helper_state_writes_persisted_identity_fields(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    helper_paths = _make_helper_paths(state_path)

    helper_state.write_helper_state(
        helper_paths,
        helper_state.HelperStateIdentity(
            runtime_id="rt-write",
            process_token="tok-write",
            helper_pid=10,
            helper_process_group=11,
            host_pid=20,
            executable=tmp_path / "runtime",
        ),
    )

    raw_payload = json.loads(state_path.read_text(encoding="utf-8"))

    assert isinstance(raw_payload, dict)
    payload = cast(dict[str, object], raw_payload)
    assert set(payload) == {item.name for item in fields(helper_state.PersistedHelperIdentity)}
    assert payload["runtime_id"] == "rt-write"
    assert payload["process_token"] == "tok-write"

    state = helper_state.read_helper_state(helper_paths)
    assert state is not None
    assert state.executable == str(tmp_path / "runtime")


def test_write_helper_state_replace_failure_preserves_existing_state_and_removes_temp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, runtime_id="previous", helper_pid=10, host_pid=20)
    helper_paths = _make_helper_paths(state_path)
    replace_sources: list[Path] = []

    def fail_replace(source: Path, destination: Path) -> None:
        assert destination == state_path
        assert source.is_file()
        replace_sources.append(source)
        raise OSError("replace failed")

    monkeypatch.setattr(helper_state.os, "replace", fail_replace)

    with pytest.raises(OSError, match="replace failed"):
        helper_state.write_helper_state(
            helper_paths,
            helper_state.HelperStateIdentity(
                runtime_id="replacement",
                process_token="tok-replacement",
                helper_pid=30,
                helper_process_group=31,
                host_pid=40,
                executable=tmp_path / "replacement-helper",
            ),
        )

    assert len(replace_sources) == 1
    assert not replace_sources[0].exists()
    state = helper_state.read_helper_state(helper_paths)
    assert state is not None
    assert state.runtime_id == "previous"
    assert tuple(state_path.parent.iterdir()) == (state_path,)


def test_helper_state_identity_preserves_optional_defaults(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    helper_paths = _make_helper_paths(state_path)

    helper_state.write_helper_state(
        helper_paths,
        helper_state.HelperStateIdentity(
            runtime_id="rt-defaults",
            helper_pid=10,
            helper_process_group=None,
            host_pid=20,
            executable=tmp_path / "runtime",
        ),
    )

    state = helper_state.read_helper_state(helper_paths)

    assert state is not None
    assert state.process_token is None
    assert state.helper_process_group is None


def test_persisted_identity_payload_rejects_bool_as_int_field() -> None:
    identity = helper_state.PersistedHelperIdentity(
        runtime_id="rt",
        process_token=None,
        helper_pid=cast(int, True),
        helper_process_group=None,
        host_pid=1,
        executable="/x",
    )

    with pytest.raises(TypeError, match="'helper_pid'"):
        helper_state._persisted_helper_identity_payload(identity)


def test_read_helper_state_accepts_missing_optional_and_unknown_fields(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    state_path.parent.mkdir(parents=True)
    state_path.write_text(
        json.dumps(
            {
                "runtime_id": "rt-min",
                "helper_pid": 10,
                "host_pid": 20,
                "executable": "/x",
                "retired_field": "ignored",
            }
        ),
        encoding="utf-8",
    )

    state = helper_state.read_helper_state(_make_helper_paths(state_path))

    assert state is not None
    assert state.runtime_id == "rt-min"
    assert state.process_token is None
    assert state.helper_process_group is None


def test_read_helper_state_returns_none_on_corrupt_json(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    state_path.parent.mkdir(parents=True)
    state_path.write_text("{ this is not valid json", encoding="utf-8")

    assert helper_state.read_helper_state(_make_helper_paths(state_path)) is None


def test_read_helper_state_returns_none_when_file_missing(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE

    assert helper_state.read_helper_state(_make_helper_paths(state_path)) is None


def test_read_helper_state_rejects_non_object_payload(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    state_path.parent.mkdir(parents=True)
    state_path.write_text("[1, 2, 3]", encoding="utf-8")

    assert helper_state.read_helper_state(_make_helper_paths(state_path)) is None


def test_read_helper_state_rejects_missing_required_field(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    state_path.parent.mkdir(parents=True)
    # helper_pid is required and must be an int; a string must be rejected.
    state_path.write_text(
        json.dumps(
            {
                "runtime_id": "rt",
                "helper_pid": "not-an-int",
                "host_pid": 1,
                "executable": "/x",
            }
        ),
        encoding="utf-8",
    )

    assert helper_state.read_helper_state(_make_helper_paths(state_path)) is None


def test_read_helper_state_rejects_bool_as_int_field(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    state_path.parent.mkdir(parents=True)
    # bool is a subclass of int in Python; the JSON guard must not accept True
    # where an integer pid is required.
    state_path.write_text(
        json.dumps(
            {
                "runtime_id": "rt",
                "helper_pid": True,
                "host_pid": 1,
                "executable": "/x",
            }
        ),
        encoding="utf-8",
    )

    assert helper_state.read_helper_state(_make_helper_paths(state_path)) is None


def test_read_helper_state_rejects_bool_as_optional_int_field(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, extra={"helper_process_group": True})

    assert helper_state.read_helper_state(_make_helper_paths(state_path)) is None


def test_state_is_protected_matches_token_or_pid() -> None:
    state = helper_state.PersistedHelperIdentity(
        runtime_id="rt",
        process_token="tok",
        helper_pid=555,
        helper_process_group=None,
        host_pid=1,
        executable="/x",
    )

    assert process_control.state_is_protected(state, protected_process_token="tok", protected_helper_pid=None)
    assert process_control.state_is_protected(state, protected_process_token=None, protected_helper_pid=555)
    assert not process_control.state_is_protected(state, protected_process_token="other", protected_helper_pid=999)
    assert not process_control.state_is_protected(state, protected_process_token=None, protected_helper_pid=None)


@pytest.mark.parametrize(
    ("process_token", "command", "expected"),
    (
        (
            "token.exact",
            '"/opt/Nexus Runtime" --nexus-web-ui-process-token=token.exact',
            True,
        ),
        (
            "token.exact",
            '"/opt/Nexus Runtime" --nexus-web-ui-runtime-id=rt '
            "--nexus-web-ui-helper-key=shared --nexus-web-ui-helper-protocol=11 "
            "--nexus-web-ui-process-token=token.other",
            False,
        ),
        (
            "token.exact",
            '"/opt/Nexus Runtime" --nexus-web-ui-process-token=token.exact.extra',
            False,
        ),
        (
            "token.exact",
            '"/opt/Other Runtime" --nexus-web-ui-process-token=token.exact',
            False,
        ),
        (
            None,
            '"/opt/Nexus Runtime" --nexus-web-ui-runtime-id=rt --nexus-web-ui-helper-key=shared',
            False,
        ),
        (
            "",
            '"/opt/Nexus Runtime" --nexus-web-ui-process-token=',
            False,
        ),
    ),
)
def test_state_process_identity_requires_exact_executable_and_process_token(
    monkeypatch: pytest.MonkeyPatch,
    process_token: str | None,
    command: str,
    expected: bool,
) -> None:
    state = helper_state.PersistedHelperIdentity(
        runtime_id="rt",
        process_token=process_token,
        helper_pid=555,
        helper_process_group=None,
        host_pid=1,
        executable="/opt/Nexus Runtime",
    )

    def _command_line(_pid: int) -> str:
        return command

    monkeypatch.setattr(process_control, "_process_command_line", _command_line)

    assert process_control._state_process_has_matching_identity(state) is expected


def test_state_process_executable_match_uses_windows_path_casing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(process_control, "is_windows", lambda: True)

    assert process_control._command_starts_with_executable(
        '"C:\\Program Files\\Nexus\\Runtime.exe" --flag',
        r"c:\program files\nexus\runtime.exe",
    )


def test_path_age_seconds_reflects_mtime(tmp_path: Path) -> None:
    target = tmp_path / "marker"
    target.write_text("x", encoding="utf-8")
    old_mtime = time.time() - 5_000.0
    os.utime(target, (old_mtime, old_mtime))

    age = orphans._path_age_seconds(target)

    assert age >= 4_900.0


def test_path_age_seconds_zero_for_missing_path(tmp_path: Path) -> None:
    assert orphans._path_age_seconds(tmp_path / "does-not-exist") == 0.0


def test_helper_paths_from_state_path_rejects_wrong_shape(tmp_path: Path) -> None:
    # A state file not under <...>/helpers/<key>/state/ must not resolve.
    bad_path = tmp_path / "runtimes" / "web_runtime_a" / "state" / _HELPER_STATE_FILE
    assert orphans._helper_paths_from_state_path(bad_path) is None


def test_helper_paths_from_state_path_accepts_runtime_layout(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_a")

    helper_paths = orphans._helper_paths_from_state_path(state_path)

    assert helper_paths is not None
    assert helper_paths.state_dir == state_path.parent
    assert helper_paths.root == state_path.parent.parent


# --------------------------------------------------------------------------- #
# cleanup_runtime_data
# --------------------------------------------------------------------------- #


def _pin_all_alive(monkeypatch: pytest.MonkeyPatch, *, alive: bool) -> None:
    def _oracle(_pid: int) -> bool:
        return alive

    _pin_pid_liveness(monkeypatch, _oracle)


def test_cleanup_runtime_data_empty_roots_report_zeros(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _redirect_runtime_roots(monkeypatch, tmp_path)
    _pin_all_alive(monkeypatch, alive=False)

    report = orphans.cleanup_runtime_data()

    assert report.runtime_dirs_scanned == 0
    assert report.runtime_dirs_removed == 0
    assert report.failed_paths == ()


def test_cleanup_runtime_data_dry_run_removes_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    # Dead helper + dead host + aged dir would normally be removed.
    state_path = _runtime_state_path(data_root, "web_runtime_dead")
    _write_state(state_path, helper_pid=10, host_pid=20)
    runtime_dir = data_root / "runtimes" / "web_runtime_dead"
    _age_path(runtime_dir, seconds=200_000.0)
    _pin_all_alive(monkeypatch, alive=False)

    report = orphans.cleanup_runtime_data(dry_run=True)

    assert report.runtime_dirs_scanned == 1
    assert report.runtime_dirs_removed == 1  # counted, but...
    assert report.helper_state_files_removed == 1  # counted, but...
    assert state_path.exists()  # ...nothing actually deleted on disk
    assert runtime_dir.exists()


def test_cleanup_runtime_data_skips_active_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_live")
    _write_state(state_path, helper_pid=10, host_pid=20)
    runtime_dir = data_root / "runtimes" / "web_runtime_live"
    _age_path(runtime_dir, seconds=200_000.0)
    # Both helper and host alive -> the runtime is active and must be left alone.
    _pin_all_alive(monkeypatch, alive=True)
    _forbid_termination(monkeypatch)

    report = orphans.cleanup_runtime_data()

    assert report.active_runtime_dirs_skipped == 1
    assert report.runtime_dirs_removed == 0
    assert report.stale_helpers_stopped == 0
    assert state_path.exists()
    assert runtime_dir.exists()


def test_cleanup_runtime_data_skips_recent_runtime_below_min_age(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_fresh")
    _write_state(state_path, helper_pid=10, host_pid=20)
    runtime_dir = data_root / "runtimes" / "web_runtime_fresh"
    # Dead helper + dead host but the directory is fresh -> keep it.
    _pin_all_alive(monkeypatch, alive=False)

    report = orphans.cleanup_runtime_data(minimum_age_seconds=1_000_000.0)

    assert report.recent_runtime_dirs_skipped == 1
    assert report.runtime_dirs_removed == 0
    assert runtime_dir.exists()


def test_cleanup_runtime_data_removes_stale_dead_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_gone")
    _write_state(state_path, helper_pid=10, host_pid=20)
    runtime_dir = data_root / "runtimes" / "web_runtime_gone"
    _age_path(runtime_dir, seconds=200_000.0)
    _age_path(state_path, seconds=200_000.0)
    # Dead helper + dead host + aged -> remove state file then the runtime dir.
    _pin_all_alive(monkeypatch, alive=False)

    report = orphans.cleanup_runtime_data()

    assert report.runtime_dirs_scanned == 1
    assert report.helper_state_files_removed == 1
    assert report.runtime_dirs_removed == 1
    assert report.stale_helpers_stopped == 0
    assert not runtime_dir.exists()


@pytest.mark.parametrize(
    "state_bytes",
    (b"not json at all", b"\xff", b"[" * 20_000 + b"]" * 20_000),
    ids=("invalid-json", "invalid-utf8", "excessive-nesting"),
)
def test_cleanup_runtime_data_removes_aged_unparseable_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state_bytes: bytes
) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_corrupt")
    state_path.parent.mkdir(parents=True)
    state_path.write_bytes(state_bytes)
    runtime_dir = data_root / "runtimes" / "web_runtime_corrupt"
    _age_path(runtime_dir, seconds=200_000.0)
    _age_path(state_path, seconds=200_000.0)
    _pin_all_alive(monkeypatch, alive=False)
    _forbid_termination(monkeypatch)

    report = orphans.cleanup_runtime_data()

    assert report.helper_state_files_removed == 1
    assert report.runtime_dirs_removed == 1
    assert not state_path.exists()


@pytest.mark.parametrize("state_bytes", (b"not json at all", b"\xff"), ids=("invalid-json", "invalid-utf8"))
def test_cleanup_runtime_data_keeps_recent_unparseable_state(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, state_bytes: bytes
) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_corrupt_fresh")
    state_path.parent.mkdir(parents=True)
    state_path.write_bytes(state_bytes)
    _pin_all_alive(monkeypatch, alive=False)

    report = orphans.cleanup_runtime_data(minimum_age_seconds=1_000_000.0)

    # A young, unreadable state file is treated as blocking, not garbage.
    assert report.helper_state_files_removed == 0
    assert report.recent_runtime_dirs_skipped == 1
    assert state_path.exists()


def test_cleanup_runtime_data_stops_stale_helper_then_clears(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_orphan")
    _write_state(state_path, helper_pid=10, host_pid=20)
    runtime_dir = data_root / "runtimes" / "web_runtime_orphan"
    _age_path(runtime_dir, seconds=200_000.0)
    # Helper alive but host dead -> the helper is orphaned and must be stopped.
    _pin_pid_liveness(monkeypatch, lambda pid: pid == 10)
    stopped = _stub_stop_state_process(monkeypatch, result=True)

    report = orphans.cleanup_runtime_data()

    assert stopped == [10]
    assert report.stale_helpers_stopped == 1
    assert report.duplicate_helpers_stopped == 0
    assert report.runtime_dirs_removed == 1


def test_cleanup_runtime_data_keeps_helper_when_stop_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_stubborn")
    _write_state(state_path, helper_pid=10, host_pid=20)
    runtime_dir = data_root / "runtimes" / "web_runtime_stubborn"
    _age_path(runtime_dir, seconds=200_000.0)
    _pin_pid_liveness(monkeypatch, lambda pid: pid == 10)
    # The helper would not die: stop reports failure, so its dir stays.
    _stub_stop_state_process(monkeypatch, result=False)

    report = orphans.cleanup_runtime_data()

    assert report.stale_helpers_stopped == 0
    assert report.active_runtime_dirs_skipped == 1
    assert report.runtime_dirs_removed == 0
    assert state_path.exists()


def test_cleanup_runtime_data_stops_duplicate_for_current_host(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_dup")
    # Same host pid, different runtime id -> a leftover duplicate for this host.
    _write_state(state_path, runtime_id="old-rt", helper_pid=10, host_pid=777)
    runtime_dir = data_root / "runtimes" / "web_runtime_dup"
    _age_path(runtime_dir, seconds=200_000.0)
    # Both alive: only the duplicate rule should mark it for stopping.
    _pin_all_alive(monkeypatch, alive=True)
    _stub_stop_state_process(monkeypatch, result=True)

    report = orphans.cleanup_runtime_data(current_runtime_id="new-rt", current_host_pid=777)

    assert report.duplicate_helpers_stopped == 1
    assert report.stale_helpers_stopped == 0


def test_cleanup_runtime_data_protected_duplicate_is_not_stopped(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    state_path = _runtime_state_path(data_root, "web_runtime_protected")
    _write_state(state_path, runtime_id="old-rt", helper_pid=10, host_pid=777, process_token="keep")
    runtime_dir = data_root / "runtimes" / "web_runtime_protected"
    _age_path(runtime_dir, seconds=200_000.0)
    _pin_all_alive(monkeypatch, alive=True)
    _forbid_termination(monkeypatch)

    report = orphans.cleanup_runtime_data(
        current_runtime_id="new-rt",
        current_host_pid=777,
        protected_process_token="keep",
    )

    # Protection wins over the duplicate rule: the helper counts as active.
    assert report.duplicate_helpers_stopped == 0
    assert report.active_runtime_dirs_skipped == 1


def test_cleanup_runtime_data_scans_process_dirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    process_dir_name = "process_1234_" + "a" * 32
    state_path = data_root / "processes" / process_dir_name / "helpers" / "shared" / "state" / _HELPER_STATE_FILE
    _write_state(state_path, helper_pid=10, host_pid=20)
    process_dir = data_root / "processes" / process_dir_name
    _age_path(process_dir, seconds=200_000.0)
    _age_path(state_path, seconds=200_000.0)
    _pin_all_alive(monkeypatch, alive=False)

    report = orphans.cleanup_runtime_data()

    assert report.runtime_dirs_scanned == 1
    assert report.runtime_dirs_removed == 1
    assert not process_dir.exists()


def test_cleanup_runtime_data_ignores_unmatched_directory_names(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    data_root, _ = _redirect_runtime_roots(monkeypatch, tmp_path)
    # A runtimes/ child without the web_runtime_ prefix is not a runtime dir.
    stray = data_root / "runtimes" / "unrelated_dir"
    stray.mkdir(parents=True)
    # A processes/ child with a malformed name is not a process dir either.
    bad_process = data_root / "processes" / "process_not_hex"
    bad_process.mkdir(parents=True)
    _pin_all_alive(monkeypatch, alive=False)

    report = orphans.cleanup_runtime_data()

    assert report.runtime_dirs_scanned == 0
    assert stray.exists()
    assert bad_process.exists()


# --------------------------------------------------------------------------- #
# cleanup_stale_helper_state
# --------------------------------------------------------------------------- #


def test_cleanup_stale_helper_state_noop_without_state(tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    # No state file: nothing to do, and definitely nothing to kill.
    orphans.cleanup_stale_helper_state(_make_helper_paths(state_path))


def test_cleanup_stale_helper_state_clears_when_helper_already_dead(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, helper_pid=10, host_pid=20)
    helper_paths = _make_helper_paths(state_path)
    _forbid_termination(monkeypatch)
    _pin_pid_liveness(monkeypatch, lambda _pid: False)

    orphans.cleanup_stale_helper_state(helper_paths)

    assert not state_path.exists()


def test_cleanup_stale_helper_state_keeps_state_when_host_alive(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, helper_pid=10, host_pid=20)
    helper_paths = _make_helper_paths(state_path)
    _forbid_termination(monkeypatch)
    # Helper and host both alive -> the helper is in use, leave it running.
    _pin_pid_liveness(monkeypatch, lambda _pid: True)

    orphans.cleanup_stale_helper_state(helper_paths)

    assert state_path.exists()


def test_cleanup_stale_helper_state_escalates_sigterm_then_sigkill(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, helper_pid=10, host_pid=20)
    helper_paths = _make_helper_paths(state_path)

    # Helper alive, host dead. The helper survives the polite quit and the
    # SIGTERM, then finally dies after SIGKILL. ``alive`` flips to False only
    # after the force signal so we exercise the full escalation ladder.
    alive_state = {"helper": True}

    def _is_alive(pid: int) -> bool:
        if pid == 10:
            return alive_state["helper"]
        return False  # host pid

    _pin_pid_liveness(monkeypatch, _is_alive)
    _silence_quit_and_wait(monkeypatch)
    _pin_identity_match(monkeypatch, matches=True)
    monkeypatch.setattr(process_control, "posix_sigkill_signal", _sigkill_signal)

    signals: list[int] = []

    def _terminate(state: helper_state.PersistedHelperIdentity, signal_number: int) -> None:
        signals.append(signal_number)
        if signal_number == _TEST_SIGKILL:
            alive_state["helper"] = False

    monkeypatch.setattr(process_control, "_terminate_state_process", _terminate)

    orphans.cleanup_stale_helper_state(helper_paths)

    assert signals == [signal.SIGTERM, _TEST_SIGKILL]
    assert not state_path.exists()


def test_cleanup_stale_helper_state_bails_on_identity_mismatch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, helper_pid=10, host_pid=20)
    helper_paths = _make_helper_paths(state_path)

    _pin_pid_liveness(monkeypatch, lambda pid: pid == 10)
    # The live pid no longer matches the recorded helper identity: pid was
    # recycled by an unrelated process, so we must not send control commands
    # or signal it at all.
    _pin_identity_match(monkeypatch, matches=False)

    def _must_not_terminate(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("must not control or signal a pid with a mismatched identity")

    monkeypatch.setattr(process_control, "_request_stale_quit", _must_not_terminate)
    monkeypatch.setattr(process_control, "_terminate_state_process", _must_not_terminate)

    orphans.cleanup_stale_helper_state(helper_paths)

    # Identity mismatch leaves the state in place for a later, safer pass.
    assert state_path.exists()


def test_cleanup_stale_helper_state_force_path_without_force_signal(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, helper_pid=10, host_pid=20)
    helper_paths = _make_helper_paths(state_path)

    alive_state = {"helper": True}

    def _is_alive(pid: int) -> bool:
        if pid == 10:
            return alive_state["helper"]
        return False

    _pin_pid_liveness(monkeypatch, _is_alive)
    _silence_quit_and_wait(monkeypatch)
    _pin_identity_match(monkeypatch, matches=True)

    def _noop_terminate(_state: helper_state.PersistedHelperIdentity, _signal_number: int) -> None:
        return None

    monkeypatch.setattr(process_control, "_terminate_state_process", _noop_terminate)
    # No POSIX SIGKILL available (Windows-style): fall back to the force path.
    monkeypatch.setattr(process_control, "posix_sigkill_signal", _no_force_signal)

    forced: list[int] = []

    def _force(pid: int) -> None:
        forced.append(pid)
        alive_state["helper"] = False

    monkeypatch.setattr(process_control, "force_terminate_windows_process_tree", _force)

    orphans.cleanup_stale_helper_state(helper_paths)

    assert forced == [10]
    assert not state_path.exists()


@pytest.mark.parametrize("force_signal", [_TEST_SIGKILL, None])
def test_cleanup_does_not_force_terminate_reused_pid(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, force_signal: int | None
) -> None:
    state_path = tmp_path / "state" / _HELPER_STATE_FILE
    _write_state(state_path, helper_pid=10, host_pid=20)
    helper_paths = _make_helper_paths(state_path)
    _pin_pid_liveness(monkeypatch, lambda pid: pid == 10)
    _silence_quit_and_wait(monkeypatch)

    identity = {"matches": True}

    def identity_matches(_state: helper_state.PersistedHelperIdentity) -> bool:
        return identity["matches"]

    monkeypatch.setattr(process_control, "_state_process_has_matching_identity", identity_matches)
    monkeypatch.setattr(process_control, "posix_sigkill_signal", lambda: force_signal)
    signals: list[int] = []
    forced: list[int] = []

    def terminate(_state: helper_state.PersistedHelperIdentity, signal_number: int) -> None:
        signals.append(signal_number)
        # The helper exits after SIGTERM, but an unrelated process receives
        # its PID before the exit wait finishes.
        identity["matches"] = False

    def force_terminate(pid: int) -> bool:
        forced.append(pid)
        return True

    monkeypatch.setattr(process_control, "_terminate_state_process", terminate)
    monkeypatch.setattr(process_control, "force_terminate_windows_process_tree", force_terminate)

    orphans.cleanup_stale_helper_state(helper_paths)

    assert signals == [signal.SIGTERM]
    assert forced == []
    assert state_path.exists()


# --------------------------------------------------------------------------- #
# Test utilities that touch only the filesystem under tmp_path.
# --------------------------------------------------------------------------- #


def _age_path(path: Path, *, seconds: float) -> None:
    """Backdate ``path``'s mtime so age-gated branches treat it as old."""

    target = time.time() - seconds
    os.utime(path, (target, target))


def _silence_quit_and_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stub the control-line quit and the exit-poll so no IO or sleeping runs."""

    def _quit(_helper_paths: WebHelperDataPaths) -> None:
        return None

    def _wait(_pid: int, *, timeout_seconds: float) -> None:
        return None

    monkeypatch.setattr(process_control, "_request_stale_quit", _quit)
    monkeypatch.setattr(process_control, "_wait_for_exit", _wait)


def _pin_identity_match(monkeypatch: pytest.MonkeyPatch, *, matches: bool) -> None:
    """Force the recorded-vs-live helper identity comparison to a fixed answer."""

    def _identity(_state: helper_state.PersistedHelperIdentity) -> bool:
        return matches

    monkeypatch.setattr(process_control, "_state_process_has_matching_identity", _identity)


def _sigkill_signal() -> int:
    return _TEST_SIGKILL


def _no_force_signal() -> int | None:
    return None


def _forbid_termination(monkeypatch: pytest.MonkeyPatch) -> None:
    """Trip any attempt to actually signal or kill a process."""

    def _boom(*_args: object, **_kwargs: object) -> Any:
        raise AssertionError("termination path must not run in this scenario")

    monkeypatch.setattr(process_control, "stop_state_process", _boom)
    monkeypatch.setattr(process_control, "_terminate_state_process", _boom)
    monkeypatch.setattr(process_control, "force_terminate_windows_process_tree", _boom)
    monkeypatch.setattr(process_control, "_request_stale_quit", _boom)
