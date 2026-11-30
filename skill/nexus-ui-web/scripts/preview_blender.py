#!/usr/bin/env python3
"""Open a Nexus UI Web add-on in the selected Blender user's normal profile.

The preview has one supported mode: persist the extension in a short-lived
background Blender process, then cold-start the normal GUI and leave it open.
This avoids isolated-profile false positives and provider re-election races.

Usage:
  python3 preview_blender.py start --blender <executable> --extensions <dir> \
      --workspace <dir> --plugin <id> --operator <id.open_window> [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

_POLL = 0.05
_POST_VERIFY_SETTLE = 0.25


def _json_out(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def _workspace_paths(raw: str) -> tuple[Path, Path]:
    workspace = Path(raw).expanduser().resolve(strict=True)
    if not workspace.is_dir():
        raise ValueError("--workspace must point to an existing task directory.")
    if not os.access(workspace, os.W_OK):
        raise ValueError("--workspace points to a task directory that is not writable.")
    diagnostics = workspace / "diagnostics"
    diagnostics.mkdir(exist_ok=True)
    return workspace, diagnostics


def _running_blender_pids(blender: str) -> list[int]:
    if sys.platform.startswith("win"):
        quoted = blender.replace("'", "''")
        command = (
            "Get-CimInstance Win32_Process | "
            f"Where-Object {{ $_.ExecutablePath -eq '{quoted}' }} | "
            "Select-Object -ExpandProperty ProcessId"
        )
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", command],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if proc.returncode != 0:
            raise RuntimeError("Unable to determine whether the target Blender is already running.")
        return [int(line.strip()) for line in proc.stdout.splitlines() if line.strip().isdigit()]

    proc = subprocess.run(
        ["ps", "-axo", "pid=,command="],
        capture_output=True,
        text=True,
        timeout=15,
    )
    if proc.returncode != 0:
        raise RuntimeError("Unable to determine whether the target Blender is already running.")
    normalized_blender = os.path.normcase(blender)
    pids: list[int] = []
    for line in proc.stdout.splitlines():
        pid_text, separator, command = line.strip().partition(" ")
        normalized_command = os.path.normcase(command.lstrip())
        if (
            separator
            and pid_text.isdigit()
            and (normalized_command == normalized_blender or normalized_command.startswith(normalized_blender + " "))
        ):
            pids.append(int(pid_text))
    return pids


def _normal_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["PYTHONUNBUFFERED"] = "1"
    environment.pop("BLENDER_USER_CONFIG", None)
    environment.pop("BLENDER_USER_EXTENSIONS", None)
    return environment


def _worker_command(
    blender: Path,
    *,
    mode: str,
    plugin: str,
    plugin_dir: Path,
    out: Path,
    operator: str | None = None,
    timeout: float | None = None,
    background: bool = False,
) -> list[str]:
    worker = Path(__file__).resolve().parent / "_preview_worker.py"
    command = [str(blender)]
    if background:
        command.append("-b")
    command.extend(
        [
            "--python",
            str(worker),
            "--",
            "--mode",
            mode,
            "--plugin",
            plugin,
            "--plugin-dir",
            str(plugin_dir),
            "--out",
            str(out),
        ]
    )
    if operator is not None:
        command.extend(["--operator", operator])
    if timeout is not None:
        command.extend(["--timeout", str(timeout)])
    return command


def _prepare_profile(
    command: list[str], *, result_path: Path, log_path: Path, environment: dict[str, str], timeout: float
) -> None:
    result_path.unlink(missing_ok=True)
    with log_path.open("w", encoding="utf-8") as prepare_log:
        prepared = subprocess.run(
            command,
            env=environment,
            stdout=prepare_log,
            stderr=subprocess.STDOUT,
            timeout=max(60.0, timeout + 30.0),
        )
    if prepared.returncode != 0 or not result_path.is_file():
        raise RuntimeError(f"Failed to prepare the normal Blender user profile; see: {log_path}")
    report = json.loads(result_path.read_text(encoding="utf-8"))
    if report.get("error") or not report.get("persistent_enabled"):
        raise RuntimeError(f"The target add-on could not be enabled persistently; see: {result_path}")


def _read_open_diagnostic(path: Path) -> tuple[dict | None, str | None]:
    if not path.is_file():
        return None, None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return None, f"Diagnostic file is temporarily unreadable: {type(exc).__name__}"
    if not isinstance(payload, dict):
        return None, "Diagnostic file is not a JSON object."
    return payload, None


def _diagnostic_matches(
    payload: dict,
    *,
    pid: int,
    plugin: str,
) -> tuple[bool, str | None]:
    if payload.get("mode") != "open":
        return False, "Diagnostic file mode is not open."
    if payload.get("plugin") != plugin:
        return False, "Diagnostic file belongs to a different add-on."
    if payload.get("pid") != pid:
        return False, "Diagnostic file belongs to a different Blender process."
    if payload.get("state") != "final":
        return False, "Diagnostic file is still in the starting state."
    return True, None


def _await_open(
    process: subprocess.Popen[bytes],
    *,
    result_path: Path,
    plugin: str,
    timeout: float,
) -> tuple[dict, int]:
    deadline = time.monotonic() + timeout
    last_detail: str | None = None
    while True:
        diagnostic, read_reason = _read_open_diagnostic(result_path)
        if read_reason is not None:
            last_detail = read_reason
        if diagnostic is not None:
            matches, match_reason = _diagnostic_matches(diagnostic, pid=process.pid, plugin=plugin)
            if matches:
                exit_code = process.poll()
                process_alive = exit_code is None
                diagnostic_verified = (
                    diagnostic.get("verified") is True
                    and diagnostic.get("ok") is True
                    and diagnostic.get("persistent_enabled") is True
                    and diagnostic.get("result") is not None
                    and diagnostic.get("error") is None
                )
                if diagnostic_verified and process_alive:
                    time.sleep(_POST_VERIFY_SETTLE)
                    exit_code = process.poll()
                    process_alive = exit_code is None
                verified = diagnostic_verified and process_alive
                if verified:
                    reason = "verified"
                    detail = None
                elif diagnostic_verified:
                    reason = "process_exited"
                    detail = (
                        "Blender completed the window-open diagnostic but exited before the preview script returned."
                    )
                else:
                    reason = "diagnostic_failed"
                    error = diagnostic.get("error")
                    if isinstance(error, dict) and isinstance(error.get("message"), str):
                        detail = error["message"]
                    else:
                        detail = "Final diagnostic verification failed."
                return (
                    {
                        "ok": verified,
                        "launch_dispatched": True,
                        "verified": verified,
                        "process_alive": process_alive,
                        "exit_code": exit_code,
                        "reason": reason,
                        "detail": detail,
                        "diagnostic": diagnostic,
                    },
                    0 if verified else 1,
                )
            if match_reason is not None:
                last_detail = match_reason

        exit_code = process.poll()
        if exit_code is not None:
            reason = "process_exited"
            return (
                {
                    "ok": False,
                    "launch_dispatched": True,
                    "verified": False,
                    "process_alive": False,
                    "exit_code": exit_code,
                    "reason": reason,
                    "detail": last_detail,
                    "diagnostic": diagnostic,
                },
                1,
            )
        if time.monotonic() >= deadline:
            reason = "timeout"
            return (
                {
                    "ok": False,
                    "launch_dispatched": True,
                    "verified": False,
                    "process_alive": True,
                    "exit_code": None,
                    "reason": reason,
                    "detail": last_detail,
                    "diagnostic": diagnostic,
                },
                1,
            )
        time.sleep(_POLL)


def _start(args: argparse.Namespace) -> int:
    workspace, diagnostics = _workspace_paths(args.workspace)
    blender = Path(args.blender).expanduser().resolve(strict=True)
    extensions = Path(args.extensions).expanduser().resolve(strict=True)
    plugin_dir = extensions / "user_default" / args.plugin
    if not blender.is_file() or not os.access(blender, os.X_OK):
        raise ValueError("--blender must point to an executable Blender program.")
    if not plugin_dir.is_dir():
        raise ValueError(f"The selected Blender version does not contain the target add-on: {plugin_dir}")
    if not args.dry_run:
        running_pids = _running_blender_pids(str(blender))
        if running_pids:
            joined = ", ".join(str(pid) for pid in running_pids)
            raise RuntimeError(
                f"The target Blender is already running (PID {joined}); refusing to start another instance "
                "that would write the same user preferences."
            )

    prepare_result = diagnostics / "prepare.json"
    prepare_log = diagnostics / "prepare.log"
    result_path = diagnostics / "diag.json"
    log_path = diagnostics / "blender.log"
    if not args.dry_run:
        for artifact in (prepare_result, prepare_log, result_path, log_path):
            artifact.unlink(missing_ok=True)
    prepare_command = _worker_command(
        blender,
        mode="prepare",
        plugin=args.plugin,
        plugin_dir=plugin_dir,
        out=prepare_result,
        background=True,
    )
    visible_command = _worker_command(
        blender,
        mode="open",
        plugin=args.plugin,
        plugin_dir=plugin_dir,
        operator=args.operator,
        out=result_path,
        timeout=args.timeout,
    )
    payload = {
        "schema": 1,
        "tool": "nexus-web-preview-blender",
        "workspace": str(workspace),
        "blender": str(blender),
        "extensions": str(extensions),
        "profile_mode": "normal",
        "persist_enable_requested": True,
        "keeps_running": True,
        "result": str(result_path),
        "log": str(log_path),
        "command": visible_command,
        "prepare_command": prepare_command,
        "prepare_result": str(prepare_result),
        "prepare_log": str(prepare_log),
    }
    if args.dry_run:
        _json_out(
            {
                **payload,
                "ok": False,
                "dry_run": True,
                "launch_dispatched": False,
                "verified": False,
                "process_alive": False,
                "exit_code": None,
                "reason": "dry_run",
                "detail": None,
                "diagnostic": None,
            }
        )
        return 0

    environment = _normal_environment()
    _prepare_profile(
        prepare_command,
        result_path=prepare_result,
        log_path=prepare_log,
        environment=environment,
        timeout=args.timeout,
    )

    popen_options: dict = {
        "env": environment,
        "stdin": subprocess.DEVNULL,
        "stderr": subprocess.STDOUT,
        "close_fds": True,
    }
    if sys.platform.startswith("win"):
        popen_options["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_options["start_new_session"] = True
    result_path.unlink(missing_ok=True)
    with log_path.open("w", encoding="utf-8") as log_handle:
        process = subprocess.Popen(visible_command, stdout=log_handle, **popen_options)

    outcome, return_code = _await_open(
        process,
        result_path=result_path,
        plugin=args.plugin,
        timeout=args.timeout,
    )
    _json_out({**payload, "pid": process.pid, "dry_run": False, **outcome})
    return return_code


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    start = subparsers.add_parser("start")
    start.add_argument("--blender", required=True)
    start.add_argument("--extensions", required=True)
    start.add_argument("--workspace", required=True)
    start.add_argument("--plugin", required=True)
    start.add_argument("--operator", required=True)
    start.add_argument("--timeout", type=float, default=30.0)
    start.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv[1:])
    return _start(args)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as exc:
        _json_out(
            {
                "schema": 1,
                "tool": "nexus-web-preview-blender",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        sys.exit(2)
