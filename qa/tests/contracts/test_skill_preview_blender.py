from __future__ import annotations

import functools
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import textwrap
import types
from pathlib import Path
from typing import NotRequired, TypedDict, cast

import pytest

from qa.tests._paths import REPO_ROOT

PREVIEW = REPO_ROOT / "skill" / "nexus-ui-web" / "scripts" / "preview_blender.py"

_FAKE_BLENDER_LAUNCHER_C = r"""
#include <windows.h>
#include <shellapi.h>
#include <stdio.h>

static void dirname_of(wchar_t* path) {
    wchar_t* slash = wcsrchr(path, L'\\');
    if (slash) *slash = L'\0';
}

static int append_char(wchar_t* buffer, size_t capacity, size_t* used, wchar_t value) {
    if (*used + 1 >= capacity) return 0;
    buffer[(*used)++] = value;
    buffer[*used] = L'\0';
    return 1;
}

static int append_quoted_arg(wchar_t* buffer, size_t capacity, size_t* used, const wchar_t* value) {
    if (*used && !append_char(buffer, capacity, used, L' ')) return 0;
    if (!append_char(buffer, capacity, used, L'"')) return 0;
    size_t backslashes = 0;
    for (const wchar_t* cursor = value; *cursor; ++cursor) {
        if (*cursor == L'\\') {
            ++backslashes;
            continue;
        }
        size_t required = (*cursor == L'"') ? backslashes * 2 + 1 : backslashes;
        for (size_t i = 0; i < required; ++i) {
            if (!append_char(buffer, capacity, used, L'\\')) return 0;
        }
        backslashes = 0;
        if (!append_char(buffer, capacity, used, *cursor)) return 0;
    }
    for (size_t i = 0; i < backslashes * 2; ++i) {
        if (!append_char(buffer, capacity, used, L'\\')) return 0;
    }
    return append_char(buffer, capacity, used, L'"');
}

int main(void) {
    wchar_t self[MAX_PATH];
    DWORD self_length = GetModuleFileNameW(NULL, self, MAX_PATH);
    if (self_length == 0 || self_length >= MAX_PATH) return 125;
    wchar_t dir[MAX_PATH];
    if (wcscpy_s(dir, MAX_PATH, self) != 0) return 125;
    dirname_of(dir);

    wchar_t python[MAX_PATH];
    DWORD python_length = SearchPathW(NULL, L"python.exe", NULL, MAX_PATH, python, NULL);
    if (python_length == 0 || python_length >= MAX_PATH) {
        return 127;
    }
    wchar_t worker[MAX_PATH];
    if (swprintf_s(worker, MAX_PATH, L"%s\\blender_worker.py", dir) < 0) return 125;

    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv) return 125;
    wchar_t cmdline[32768];
    cmdline[0] = L'\0';
    size_t used = 0;
    if (!append_quoted_arg(cmdline, 32768, &used, python) ||
        !append_quoted_arg(cmdline, 32768, &used, worker)) {
        LocalFree(argv);
        return 125;
    }
    for (int i = 1; i < argc; i++) {
        if (!append_quoted_arg(cmdline, 32768, &used, argv[i])) {
            LocalFree(argv);
            return 125;
        }
    }
    LocalFree(argv);

    wchar_t wrapper_pid[32];
    if (swprintf_s(wrapper_pid, 32, L"%lu", GetCurrentProcessId()) < 0 ||
        !SetEnvironmentVariableW(L"_WRAPPER_PID", wrapper_pid)) return 125;

    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof(si));
    si.cb = sizeof(si);
    ZeroMemory(&pi, sizeof(pi));
    if (!CreateProcessW(NULL, cmdline, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        return 126;
    }
    DWORD exit_code = 125;
    if (WaitForSingleObject(pi.hProcess, INFINITE) == WAIT_OBJECT_0) {
        if (!GetExitCodeProcess(pi.hProcess, &exit_code)) exit_code = 125;
    }
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return (int)exit_code;
}
"""


@functools.lru_cache(maxsize=1)
def _windows_fake_blender_launcher() -> Path:
    """Compile the fake-blender launcher once with the repo-pinned Zig."""
    zig_root = REPO_ROOT / "Zig"
    zig_candidates = sorted(zig_root.glob("zig-*/zig.exe")) if zig_root.is_dir() else []
    if not zig_candidates:
        pytest.skip("preview launcher needs the repo-local Zig toolchain")
    zig = zig_candidates[-1]
    build_dir = REPO_ROOT / ".cache" / "fake_blender_launcher"
    build_dir.mkdir(parents=True, exist_ok=True)
    source = build_dir / "launcher.c"
    target = build_dir / "blender.exe"
    source.write_text(_FAKE_BLENDER_LAUNCHER_C, encoding="utf-8")
    env = dict(os.environ)
    env["ZIG_GLOBAL_CACHE_DIR"] = str(build_dir / "zig-global")
    env["ZIG_LOCAL_CACHE_DIR"] = str(build_dir / "zig-local")
    result = subprocess.run(
        (str(zig), "cc", "-target", "x86_64-windows-gnu", "-O2", "-o", str(target), str(source), "-lshell32"),
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(f"cannot compile fake blender launcher: {result.stderr[-1000:]}")
    return target


class _PreviewReport(TypedDict):
    ok: bool
    pid: NotRequired[int]
    command: list[str]
    prepare_command: list[str]
    extensions: str
    profile_mode: str
    keeps_running: bool
    persist_enable_requested: bool
    dry_run: bool
    launch_dispatched: bool
    verified: bool
    process_alive: bool
    exit_code: int | None
    reason: str
    detail: str | None
    diagnostic: dict[str, object] | None


def _fixture(tmp_path: Path, *, behavior: str = "success") -> tuple[Path, Path, Path]:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    extensions = tmp_path / "extensions"
    (extensions / "user_default" / "demo_plugin").mkdir(parents=True)
    worker = tmp_path / "blender_worker.py"
    worker.write_text(
        textwrap.dedent(
            f"""\
            import json
            import os
            import sys
            import time
            from pathlib import Path

            arguments = sys.argv[1:]
            mode = arguments[arguments.index('--mode') + 1]
            output = Path(arguments[arguments.index('--out') + 1])
            plugin = arguments[arguments.index('--plugin') + 1]

            def write(payload):
                output.write_text(json.dumps(payload), encoding='utf-8')

            if mode == 'prepare':
                write({{'mode': 'prepare', 'plugin': plugin, 'persistent_enabled': True}})
                raise SystemExit(0)

            if {behavior!r} == 'early_exit':
                raise SystemExit(17)

            write({{
                'mode': 'open', 'plugin': plugin, 'pid': int(os.environ.get('_WRAPPER_PID', os.getpid())),
                'state': 'starting', 'ok': False, 'verified': False,
            }})
            if {behavior!r} == 'timeout':
                time.sleep(60)
            else:
                time.sleep(0.03)
                if {behavior!r} == 'diagnostic_failure':
                    write({{
                        'mode': 'open', 'plugin': plugin, 'pid': int(os.environ.get('_WRAPPER_PID', os.getpid())),
                        'state': 'final', 'ok': False, 'verified': False,
                        'persistent_enabled': True, 'result': None,
                        'error': {{'type': 'RuntimeError', 'message': 'operator failed'}},
                    }})
                else:
                    write({{
                        'mode': 'open', 'plugin': plugin, 'pid': int(os.environ.get('_WRAPPER_PID', os.getpid())),
                        'state': 'final', 'ok': True, 'verified': True,
                        'persistent_enabled': True, 'result': "{{'FINISHED'}}", 'error': None,
                    }})
                if {behavior!r} == 'success_then_exit':
                    raise SystemExit(23)
                while True:
                    time.sleep(1)
            """
        ),
        encoding="utf-8",
    )
    if os.name == "nt":
        # Windows cannot exec an extensionless script, and a .cmd wrapper
        # detaches the pid the preview tracks. Use a tiny compiled launcher
        # that is the worker's direct parent and forwards its own pid.
        blender = tmp_path / "blender.exe"
        shutil.copy2(_windows_fake_blender_launcher(), blender)
    else:
        blender = tmp_path / "blender"
        blender.write_text(f"#!/bin/sh\nexec python3 '{worker}' \"$@\"\n", encoding="utf-8")
        blender.chmod(0o755)
    return workspace, extensions, blender


def _dry_run(tmp_path: Path) -> _PreviewReport:
    workspace, extensions, blender = _fixture(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(PREVIEW),
            "start",
            "--blender",
            str(blender),
            "--extensions",
            str(extensions),
            "--workspace",
            str(workspace),
            "--plugin",
            "demo_plugin",
            "--operator",
            "demo_plugin.open_window",
            "--dry-run",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    payload: object = json.loads(result.stdout)
    assert isinstance(payload, dict)
    assert (workspace / "diagnostics").is_dir()
    return cast(_PreviewReport, payload)


def _option(command: list[str], name: str) -> str:
    return command[command.index(name) + 1]


def _run_preview(
    tmp_path: Path, *, behavior: str, timeout: float = 1.0
) -> tuple[subprocess.CompletedProcess[str], Path]:
    workspace, extensions, blender = _fixture(tmp_path, behavior=behavior)
    result = subprocess.run(
        [
            sys.executable,
            str(PREVIEW),
            "start",
            "--blender",
            str(blender),
            "--extensions",
            str(extensions),
            "--workspace",
            str(workspace),
            "--plugin",
            "demo_plugin",
            "--operator",
            "demo_plugin.open_window",
            "--timeout",
            str(timeout),
        ],
        capture_output=True,
        text=True,
    )
    return result, workspace


def _payload(result: subprocess.CompletedProcess[str]) -> _PreviewReport:
    payload: object = json.loads(result.stdout)
    assert isinstance(payload, dict)
    return cast(_PreviewReport, payload)


def _stop_fake_blender(payload: _PreviewReport) -> None:
    if payload["process_alive"]:
        pid = payload.get("pid")
        assert pid is not None
        if os.name == "nt":
            # The compiled launcher owns the worker as a child process; kill the
            # whole tree so no orphaned worker survives the test.
            subprocess.run(("taskkill", "/F", "/T", "/PID", str(pid)), check=False, capture_output=True)
        else:
            os.kill(pid, signal.SIGTERM)


def test_preview_persists_profile_before_cold_gui_start(tmp_path: Path) -> None:
    payload = _dry_run(tmp_path)

    prepare_command = payload["prepare_command"]
    visible_command = payload["command"]
    assert "-b" in prepare_command
    assert prepare_command[prepare_command.index("--python") + 1].endswith("_preview_worker.py")
    assert visible_command[visible_command.index("--python") + 1].endswith("_preview_worker.py")
    assert _option(prepare_command, "--mode") == "prepare"
    assert _option(visible_command, "--mode") == "open"
    for command in (prepare_command, visible_command):
        assert Path(_option(command, "--plugin-dir")) == Path(payload["extensions"]) / "user_default" / "demo_plugin"
    assert "--save-preferences" not in visible_command
    assert payload["profile_mode"] == "normal"
    assert payload["persist_enable_requested"] is True
    assert payload["keeps_running"] is True


def test_preview_rejects_removed_isolated_mode(tmp_path: Path) -> None:
    workspace, extensions, blender = _fixture(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(PREVIEW),
            "start",
            "--blender",
            str(blender),
            "--extensions",
            str(extensions),
            "--workspace",
            str(workspace),
            "--plugin",
            "demo_plugin",
            "--operator",
            "demo_plugin.open_window",
            "--isolated",
            "--dry-run",
        ],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 2
    assert "--isolated" in result.stderr


def test_preview_waits_for_verified_final_diagnostic_and_cleans_previous_result(tmp_path: Path) -> None:
    workspace, extensions, blender = _fixture(tmp_path)
    diagnostics = workspace / "diagnostics"
    diagnostics.mkdir()
    (diagnostics / "diag.json").write_text(
        json.dumps({"mode": "open", "plugin": "demo_plugin", "pid": 1, "state": "final", "ok": True}),
        encoding="utf-8",
    )
    (diagnostics / "blender.log").write_text("old run", encoding="utf-8")

    result = subprocess.run(
        [
            sys.executable,
            str(PREVIEW),
            "start",
            "--blender",
            str(blender),
            "--extensions",
            str(extensions),
            "--workspace",
            str(workspace),
            "--plugin",
            "demo_plugin",
            "--operator",
            "demo_plugin.open_window",
            "--timeout",
            "5",
        ],
        capture_output=True,
        text=True,
    )
    payload = _payload(result)
    try:
        assert result.returncode == 0
        assert payload["ok"] is True
        assert payload["launch_dispatched"] is True
        assert payload["verified"] is True
        assert payload["process_alive"] is True
        assert payload["exit_code"] is None
        assert payload["reason"] == "verified"
        diagnostic = payload["diagnostic"]
        assert diagnostic is not None
        pid = payload.get("pid")
        assert pid is not None
        assert diagnostic["state"] == "final"
        assert diagnostic["pid"] == pid
        assert (workspace / "diagnostics" / "blender.log").read_text(encoding="utf-8") != "old run"
    finally:
        _stop_fake_blender(payload)


def test_preview_reports_early_exit_without_accepting_stale_diagnostic(tmp_path: Path) -> None:
    result, workspace = _run_preview(tmp_path, behavior="early_exit")
    payload = _payload(result)

    assert result.returncode == 1
    assert payload["ok"] is False
    assert payload["launch_dispatched"] is True
    assert payload["verified"] is False
    assert payload["process_alive"] is False
    assert payload["exit_code"] == 17
    assert payload["reason"] == "process_exited"
    assert payload["diagnostic"] is None
    assert not (workspace / "diagnostics" / "diag.json").exists()


def test_preview_rejects_successful_diagnostic_when_blender_has_already_exited(tmp_path: Path) -> None:
    result, _ = _run_preview(tmp_path, behavior="success_then_exit")
    payload = _payload(result)

    assert result.returncode == 1
    assert payload["ok"] is False
    assert payload["verified"] is False
    assert payload["process_alive"] is False
    assert payload["exit_code"] == 23
    assert payload["reason"] == "process_exited"
    diagnostic = payload["diagnostic"]
    assert diagnostic is not None
    assert diagnostic["state"] == "final"


def test_preview_reports_final_diagnostic_failure_and_keeps_blender_running(tmp_path: Path) -> None:
    result, _ = _run_preview(tmp_path, behavior="diagnostic_failure")
    payload = _payload(result)
    try:
        assert result.returncode == 1
        assert payload["ok"] is False
        assert payload["verified"] is False
        assert payload["process_alive"] is True
        assert payload["exit_code"] is None
        assert payload["reason"] == "diagnostic_failed"
        assert payload["detail"] == "operator failed"
    finally:
        _stop_fake_blender(payload)


def test_preview_reports_timeout_and_leaves_blender_running(tmp_path: Path) -> None:
    # The deadline must outlast startup of the fake process on Windows.
    result, _ = _run_preview(tmp_path, behavior="timeout", timeout=2.0)
    payload = _payload(result)
    try:
        assert result.returncode == 1
        assert payload["ok"] is False
        assert payload["launch_dispatched"] is True
        assert payload["verified"] is False
        assert payload["process_alive"] is True
        assert payload["exit_code"] is None
        assert payload["reason"] == "timeout"
        diagnostic = payload["diagnostic"]
        assert diagnostic is not None
        assert diagnostic["state"] == "starting"
    finally:
        _stop_fake_blender(payload)


def test_preview_dry_run_does_not_claim_verification_or_launch(tmp_path: Path) -> None:
    payload = _dry_run(tmp_path)

    assert payload["ok"] is False
    assert payload["dry_run"] is True
    assert payload["launch_dispatched"] is False
    assert payload["verified"] is False
    assert payload["process_alive"] is False
    assert payload["exit_code"] is None
    assert payload["reason"] == "dry_run"
    assert payload["diagnostic"] is None


def test_worker_diagnostic_write_replaces_destination_atomically(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_bpy = types.ModuleType("bpy")
    monkeypatch.setitem(sys.modules, "bpy", fake_bpy)
    worker_path = REPO_ROOT / "skill" / "nexus-ui-web" / "scripts" / "_preview_worker.py"
    spec = importlib.util.spec_from_file_location("preview_worker_for_test", worker_path)
    assert spec is not None and spec.loader is not None
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)

    destination = tmp_path / "diagnostics" / "diag.json"
    worker._write(str(destination), {"state": "starting"})
    observed: list[tuple[Path, Path]] = []
    original_replace = worker.os.replace

    def record_replace(
        source: str | os.PathLike[str],
        target: str | os.PathLike[str],
    ) -> None:
        observed.append((Path(source), Path(target)))
        original_replace(source, target)

    monkeypatch.setattr(worker.os, "replace", record_replace)
    worker._write(str(destination), {"state": "final", "ok": True})

    assert json.loads(destination.read_text(encoding="utf-8"))["state"] == "final"
    assert observed and observed[0][1] == destination
    assert observed[0][0] != destination
    assert not list(destination.parent.glob("*.tmp"))


def test_worker_prepare_saves_newly_enabled_extension_before_cold_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = {"enabled_in_preferences": False, "enabled_now": False, "save_count": 0}
    fake_bpy = types.ModuleType("bpy")

    def addon_enable(*, module: str) -> None:
        assert module == "bl_ext.user_default.demo_plugin"
        state["enabled_in_preferences"] = True
        state["enabled_now"] = True

    def save_userpref() -> None:
        state["save_count"] += 1

    fake_bpy.__dict__["ops"] = types.SimpleNamespace(
        preferences=types.SimpleNamespace(addon_enable=addon_enable),
        wm=types.SimpleNamespace(save_userpref=save_userpref),
    )
    fake_addon_utils = types.ModuleType("addon_utils")

    def check(module: str) -> tuple[bool, bool]:
        assert module == "bl_ext.user_default.demo_plugin"
        return bool(state["enabled_in_preferences"]), bool(state["enabled_now"])

    fake_addon_utils.__dict__["check"] = check
    monkeypatch.setitem(sys.modules, "bpy", fake_bpy)
    monkeypatch.setitem(sys.modules, "addon_utils", fake_addon_utils)

    worker_path = REPO_ROOT / "skill" / "nexus-ui-web" / "scripts" / "_preview_worker.py"
    spec = importlib.util.spec_from_file_location("preview_worker_prepare_test", worker_path)
    assert spec is not None and spec.loader is not None
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)

    plugin_dir = tmp_path / "demo_plugin"
    plugin_dir.mkdir()
    source = plugin_dir / "__init__.py"
    source.touch()
    module_name = "bl_ext.user_default.demo_plugin"
    module_spec = importlib.util.spec_from_file_location(module_name, source)
    assert module_spec is not None
    monkeypatch.setitem(sys.modules, module_name, importlib.util.module_from_spec(module_spec))
    destination = tmp_path / "prepare.json"
    options = types.SimpleNamespace(
        plugin="demo_plugin",
        module=module_name,
        plugin_dir=plugin_dir,
        out=str(destination),
    )

    other_copy = tmp_path / "other" / "demo_plugin"
    other_copy.mkdir(parents=True)
    other_entry = other_copy / "__init__.py"
    if os.name == "nt":
        other_entry.touch()
    else:
        # A shared bootstrap file does not make two add-on directories identical.
        other_entry.symlink_to(source)
    options.plugin_dir = other_copy
    assert worker._prepare(options) == 2
    assert state["save_count"] == 0 and not state["enabled_now"]
    options.plugin_dir = plugin_dir
    assert worker._prepare(options) == 0
    report = json.loads(destination.read_text(encoding="utf-8"))
    assert state["save_count"] == 1
    assert report["enabled_in_preferences_before"] is False
    assert report["preferences_saved"] is True
    assert report["persistent_enabled"] is True
    assert report["verified"] is True


def test_worker_open_mode_keeps_blender_event_loop_alive(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_bpy = types.ModuleType("bpy")
    monkeypatch.setitem(sys.modules, "bpy", fake_bpy)
    worker_path = REPO_ROOT / "skill" / "nexus-ui-web" / "scripts" / "_preview_worker.py"
    spec = importlib.util.spec_from_file_location("preview_worker_lifecycle_test", worker_path)
    assert spec is not None and spec.loader is not None
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)

    options = types.SimpleNamespace(mode="open")
    opened: list[object] = []
    monkeypatch.setattr(worker, "_parse_args", lambda: options)
    monkeypatch.setattr(worker, "_open", opened.append)

    assert worker.main() is None
    assert opened == [options]
