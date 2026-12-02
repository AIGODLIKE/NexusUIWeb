"""Nexus Agent demo local bridge lifecycle.

The Nexus Agent demo page talks to a loopback aiohttp bridge (AI service proxy
plus the Blender MCP tool loop) on ``http://127.0.0.1:37621``. This module owns
both that bridge process and the optional one-click environment preparation.
The demo window always opens first, then presents preparation, startup, and
retry states without blocking Blender. A slow Blender timer watches the formal
window registry and stops the bridge once the window is gone, and panel
shutdown stops it unconditionally. The bridge additionally couples its own
lifetime to the spawn stdin pipe (see ``bridge/agent_bridge/server.py``), so
even a crashed Blender cannot leak a background process.

The bridge runs from a dedicated environment in the user cache directory;
Blender's bundled Python never imports aiohttp or mcp. The page can prepare
that environment with one click, while ``setup_bridge.py`` remains the direct
command-line entry. Machine-local configuration and logs also stay outside
``examples``.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import BinaryIO

from ...shared import _blender, _surface_adapter
from .._catalog import _PANEL_PLUGIN_ID
from .bridge.agent_bridge.local_paths import (
    BRIDGE_PORT_BUSY_EXIT_CODE,
    BRIDGE_READY_LINE,
    SESSION_TOKEN_ENV,
    environment_preparation_running,
    locked_aiohttp_version,
    nexus_agent_local_paths,
)

WINDOW_KEY = "nexus_agent"

_BRIDGE_ROOT = Path(__file__).resolve().parent / "bridge"
_SETUP_SCRIPT = Path(__file__).resolve().parent / "setup_bridge.py"
_LOCAL_PATHS = nexus_agent_local_paths()
_LOCAL_CONFIG_PATH = _LOCAL_PATHS.bridge_config_path
_LOG_PATH = _LOCAL_PATHS.bridge_log_path
_SETUP_LOG_PATH = _LOCAL_PATHS.cache_dir / "logs" / "setup.log"
_HEALTH_TIMEOUT_SECONDS = 0.15
_CLOSE_WATCH_INTERVAL_SECONDS = 2.0

_process: subprocess.Popen[bytes] | None = None
_session_token: str | None = None
_bridge_ready = threading.Event()
_setup_process: subprocess.Popen[bytes] | None = None
_setup_error_key = ""
_bridge_error_key = ""
_bridge_online = False


def _online_access() -> bool:
    bpy = _blender.load_bpy_module()
    return bool(getattr(getattr(bpy, "app", None), "online_access", False))


def prepare_window_open() -> tuple[bool, str]:
    """Let the page own missing-environment and bridge startup feedback."""

    startup_snapshot(retry_connection=True)
    return (True, "")


def startup_snapshot(*, retry_connection: bool = False) -> dict[str, object]:
    """Return the current user-facing startup phase, advancing finished work."""

    global _bridge_error_key, _process, _session_token, _setup_error_key, _setup_process  # noqa: PLW0603
    setup_process = _setup_process
    if setup_process is not None:
        return_code = setup_process.poll()
        if return_code is None:
            return _startup_item("preparing", "startup.downloading")
        _setup_process = None
        if return_code != 0 or not _venv_python_path().is_file():
            _setup_error_key = "startup.prepareFailed"
        else:
            _setup_error_key = ""
            _bridge_error_key = ""

    pending = _pending_environment_preparation()
    if pending is not None:
        if pending["phase"] == "preparing":
            _setup_error_key = ""
            _bridge_error_key = ""
        return pending
    if any(
        os.path.lexists(path)
        for path in (_LOCAL_PATHS.staging_env_dir, _LOCAL_PATHS.previous_env_dir, _LOCAL_PATHS.preparation_state_path)
    ):
        return _startup_item("error", "startup.cleanupIncomplete")

    online = _online_access()
    if _process is not None and online != _bridge_online and not stop_bridge():
        return _startup_item("error", "startup.stopFailed")
    process = _process
    if process is not None:
        return_code = process.poll()
        if return_code is None:
            return _startup_item("starting", "startup.preparing")
        if process.stdin is not None:
            process.stdin.close()
        _process = None
        _session_token = None
        _bridge_error_key = "startup.portBusy" if return_code == BRIDGE_PORT_BUSY_EXIT_CODE else "startup.bridgeFailed"

    if retry_connection and _bridge_error_key == "startup.portBusy":
        _bridge_error_key = ""
    python_path = _venv_python_path()
    installed = python_path.is_file()
    if _setup_error_key and not installed:
        return _startup_item("error", _setup_error_key)
    if _bridge_error_key:
        return _startup_item("error", _bridge_error_key)
    if not installed:
        if not online:
            return _startup_item("error", "startup.offline")
        if _find_uv_path() is None:
            return _startup_item("missing", "startup.uvMissing")
        return _startup_item("missing", "startup.setupMessage")

    if _bridge_port_in_use():
        _bridge_error_key = "startup.portBusy"
        return _startup_item("error", _bridge_error_key)
    _start_bridge(python_path, online)
    if _bridge_error_key:
        return _startup_item("error", _bridge_error_key)
    return _startup_item("starting", "startup.preparing")


def request_environment_prepare() -> dict[str, object]:
    """Start one non-blocking repair/install attempt and return its phase."""

    global _bridge_error_key, _setup_error_key, _setup_process  # noqa: PLW0603
    setup_process = _setup_process
    if setup_process is not None and setup_process.poll() is None:
        return _startup_item("preparing", "startup.downloading")

    pending = _pending_environment_preparation()
    if pending is not None:
        return pending
    if not _online_access():
        return _startup_item("error", "startup.offline")
    uv_path = _find_uv_path()
    if uv_path is None:
        _setup_error_key = "startup.uvMissing"
        return _startup_item("error", _setup_error_key)

    if not stop_bridge():
        return _startup_item("error", "startup.stopFailed")
    if _bridge_port_in_use():
        _bridge_error_key = "startup.portBusy"
        return _startup_item("error", _bridge_error_key)
    _setup_error_key = ""
    _bridge_error_key = ""
    env = _child_environment(extra_path=uv_path.parent)
    env["NEXUS_AGENT_UV_PATH"] = str(uv_path)
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        _SETUP_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with _SETUP_LOG_PATH.open("wb") as log_handle:
            _setup_process = subprocess.Popen(
                [
                    str(uv_path),
                    "run",
                    "--isolated",
                    "--no-project",
                    "--python",
                    "3.11",
                    str(_SETUP_SCRIPT),
                ],
                cwd=str(_SETUP_SCRIPT.parent),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=log_handle,
                start_new_session=sys.platform != "win32",
                creationflags=creationflags,
            )
    except OSError:
        _setup_error_key = "startup.prepareFailed"
        return _startup_item("error", _setup_error_key)
    return _startup_item("preparing", "startup.downloading")


def _startup_item(phase: str, message_key: str) -> dict[str, object]:
    return {
        "phase": phase,
        "messageKey": message_key,
        "targetVersion": locked_aiohttp_version(),
        "preparationErrorKey": _setup_error_key,
    }


def _pending_environment_preparation() -> dict[str, object] | None:
    try:
        if environment_preparation_running(_LOCAL_PATHS):
            return _startup_item("preparing", "startup.downloading")
    except OSError:
        return _startup_item("error", "startup.prepareFailed")
    return None


def _start_bridge(python_path: Path, online: bool) -> None:
    """Start only the bridge process owned by this demo lifecycle."""

    global _bridge_error_key, _bridge_online, _bridge_ready, _process, _session_token  # noqa: PLW0603
    session_token = secrets.token_urlsafe(32)
    env = _spawn_environment(session_token=session_token)
    if env is None:
        _bridge_error_key = "startup.configFailed"
        return
    try:
        env["NEXUS_AGENT_ONLINE_ACCESS"] = "1" if online else "0"
        process = _spawn_bridge(python_path, env)
    except OSError:
        _bridge_error_key = "startup.bridgeFailed"
        return
    _bridge_online = online
    _bridge_ready = threading.Event()
    _process = process
    _session_token = session_token
    _bridge_error_key = ""
    assert process.stdout is not None  # _spawn_bridge creates the private readiness pipe.
    try:
        threading.Thread(target=_wait_for_listening, args=(process.stdout, _bridge_ready), daemon=True).start()
    except RuntimeError:
        process.stdout.close()
        _bridge_error_key = "startup.bridgeFailed" if stop_bridge() else "startup.stopFailed"


def _wait_for_listening(stream: BinaryIO, ready: threading.Event) -> None:
    # The event belongs to one launch. An old reader can never mark a replacement ready.
    with stream:
        for line in stream:
            if line == BRIDGE_READY_LINE:
                ready.set()
                return


def current_session_token() -> str | None:
    """Return the in-memory capability for the currently owned bridge process."""

    process = _process
    if process is None or process.poll() is not None or not _bridge_ready.is_set():
        return None
    return _session_token


def notify_window_opened() -> None:
    """Arm the close watch after the demo window opened successfully."""

    _ensure_close_watch_timer()


def notify_window_closed() -> None:
    """Stop the bridge immediately when the panel toggles the window closed."""

    stop_bridge()


def shutdown() -> None:
    """Stop the bridge and the close watch during panel/process teardown."""

    _remove_close_watch_timer()
    stop_bridge()


def stop_bridge() -> bool:
    """Stop the owned bridge process; foreign bridges are left untouched."""

    global _process, _session_token  # noqa: PLW0603 - revoke the matching session capability.
    process = _process
    if process is None or process.poll() is not None:
        _process = None
        _session_token = None
        return True
    stdin = process.stdin
    if stdin is not None:
        try:
            stdin.close()
        except OSError:
            pass
    # Closing stdin asks the bridge to exit through its lifetime watch; only
    # escalate to terminate/kill when that graceful path stalls.
    try:
        process.wait(timeout=1.0)
        _process = None
        _session_token = None
        return True
    except subprocess.TimeoutExpired:
        pass
    try:
        process.terminate()
    except OSError:
        return False
    try:
        process.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        try:
            process.kill()
        except OSError:
            return False
        try:
            process.wait(timeout=1.0)
        except subprocess.TimeoutExpired:
            return False
    _process = None
    _session_token = None
    return True


def _spawn_bridge(python_path: Path, env: dict[str, str]) -> subprocess.Popen[bytes]:
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _LOG_PATH.open("wb") as log_handle:
        return subprocess.Popen(
            [str(python_path), "-m", "agent_bridge.server", "--notify-ready"],
            cwd=str(_BRIDGE_ROOT),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log_handle,
            start_new_session=sys.platform != "win32",
            creationflags=creationflags,
        )


def _bridge_port_in_use() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 37621), timeout=_HEALTH_TIMEOUT_SECONDS):
            return True
    except OSError:
        return False


def _venv_python_path() -> Path:
    return _LOCAL_PATHS.bridge_python_path()


def _find_uv_path() -> Path | None:
    discovered = shutil.which("uv")
    if discovered:
        return Path(discovered)
    executable_name = "uv.exe" if sys.platform == "win32" else "uv"
    candidates = (
        Path.home() / ".local" / "bin" / executable_name,
        Path("/opt/homebrew/bin") / executable_name,
        Path("/usr/local/bin") / executable_name,
    )
    return next((candidate for candidate in candidates if candidate.is_file()), None)


def _child_environment(*, extra_path: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    path_parts = [part for part in env.get("PATH", "").split(os.pathsep) if part]
    directories = [Path.home() / ".local" / "bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")]
    if extra_path is not None:
        directories.insert(0, extra_path)
    for directory in directories:
        text = str(directory)
        if directory.is_dir() and text not in path_parts:
            path_parts.append(text)
    env["PATH"] = os.pathsep.join(path_parts)
    return env


def _spawn_environment(*, session_token: str) -> dict[str, str] | None:
    env = _child_environment()
    env["NEXUS_AGENT_CONFIG_PATH"] = str(_LOCAL_PATHS.agent_config_path)
    env[SESSION_TOKEN_ENV] = session_token
    if not _LOCAL_CONFIG_PATH.is_file():
        return env
    try:
        raw = json.loads(_LOCAL_CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    blender_mcp_dir = raw.get("blenderMcpDir") if isinstance(raw, dict) else None
    if isinstance(blender_mcp_dir, str) and blender_mcp_dir:
        env["NEXUS_AGENT_BLENDER_MCP_DIR"] = blender_mcp_dir
    return env


def _demo_window_open() -> bool:
    runtime_adapter = _surface_adapter.import_web_runtime_panel_adapter()
    if runtime_adapter is None:
        return False
    try:
        return runtime_adapter.window_exists(plugin_id=_PANEL_PLUGIN_ID, window_key=WINDOW_KEY)
    except RuntimeError:
        return False


def _close_watch_tick() -> float | None:
    if _demo_window_open():
        if _process is not None and _bridge_online != _online_access():
            startup_snapshot()
        return _CLOSE_WATCH_INTERVAL_SECONDS
    return None if stop_bridge() else _CLOSE_WATCH_INTERVAL_SECONDS


def _blender_timers() -> object | None:
    bpy = _blender.load_bpy_module()
    if bpy is None:
        return None
    return getattr(getattr(bpy, "app", None), "timers", None)


def _ensure_close_watch_timer() -> None:
    timers = _blender_timers()
    register = getattr(timers, "register", None)
    if not callable(register):
        return
    is_registered = getattr(timers, "is_registered", None)
    if callable(is_registered) and is_registered(_close_watch_tick):
        return
    register(_close_watch_tick, first_interval=_CLOSE_WATCH_INTERVAL_SECONDS)


def _remove_close_watch_timer() -> None:
    timers = _blender_timers()
    is_registered = getattr(timers, "is_registered", None)
    unregister = getattr(timers, "unregister", None)
    if not callable(is_registered) or not callable(unregister):
        return
    if not is_registered(_close_watch_tick):
        return
    try:
        unregister(_close_watch_tick)
    except ValueError:
        pass


__all__ = [
    "WINDOW_KEY",
    "current_session_token",
    "notify_window_closed",
    "notify_window_opened",
    "prepare_window_open",
    "request_environment_prepare",
    "shutdown",
    "startup_snapshot",
    "stop_bridge",
]
