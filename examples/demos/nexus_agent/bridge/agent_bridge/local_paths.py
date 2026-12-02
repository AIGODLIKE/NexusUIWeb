"""Cross-platform user paths owned by the Nexus Agent demo."""

from __future__ import annotations

import errno
import os
import sys
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path

_PRODUCT_DIRECTORY_NAME = "Nexus UI Web"
_DEMO_DIRECTORY_PARTS = ("examples", "nexus_agent")

SESSION_TOKEN_ENV = "NEXUS_AGENT_SESSION_TOKEN"
SESSION_TOKEN_HEADER = "X-Nexus-Agent-Session"
# Report a bind conflict to the launcher even if the port is free again when it polls.
BRIDGE_PORT_BUSY_EXIT_CODE = 75
BRIDGE_READY_LINE = b"nexus-agent-ready\n"


@dataclass(frozen=True, slots=True)
class _NexusAgentLocalPaths:
    """Writable state kept outside the source and extension directories."""

    cache_dir: Path
    bridge_env_dir: Path
    bridge_log_path: Path
    agent_config_path: Path
    bridge_config_path: Path

    @property
    def staging_env_dir(self) -> Path:
        return self.bridge_env_dir.with_name(f"{self.bridge_env_dir.name}.next")

    @property
    def previous_env_dir(self) -> Path:
        return self.bridge_env_dir.with_name(f"{self.bridge_env_dir.name}.previous")

    @property
    def preparation_lock_path(self) -> Path:
        return self.cache_dir / "prepare.lock"

    @property
    def preparation_state_path(self) -> Path:
        return self.cache_dir / "prepare.json"

    def bridge_python_path(self) -> Path:
        if sys.platform == "win32":
            return self.bridge_env_dir / "Scripts" / "python.exe"
        return self.bridge_env_dir / "bin" / "python3"


def _config_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / _PRODUCT_DIRECTORY_NAME / "config"
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / _PRODUCT_DIRECTORY_NAME / "config"
    return Path.home() / ".config" / _PRODUCT_DIRECTORY_NAME


def _cache_root() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / _PRODUCT_DIRECTORY_NAME
    if sys.platform == "win32":
        local_appdata = os.environ.get("LOCALAPPDATA")
        base = Path(local_appdata) if local_appdata else Path.home() / "AppData" / "Local"
        return base / _PRODUCT_DIRECTORY_NAME / "cache"
    return Path.home() / ".cache" / _PRODUCT_DIRECTORY_NAME


def nexus_agent_local_paths() -> _NexusAgentLocalPaths:
    """Return the Nexus Agent demo's user configuration and cache paths."""

    config_dir = _config_root().joinpath(*_DEMO_DIRECTORY_PARTS)
    cache_dir = _cache_root().joinpath(*_DEMO_DIRECTORY_PARTS)
    return _NexusAgentLocalPaths(
        cache_dir=cache_dir,
        bridge_env_dir=cache_dir / "bridge_env",
        bridge_log_path=cache_dir / "logs" / "bridge.log",
        agent_config_path=config_dir / "agent.local.json",
        bridge_config_path=config_dir / "bridge.local.json",
    )


@cache
def locked_aiohttp_version() -> str:
    lock_path = Path(__file__).resolve().parents[1] / "uv.lock"
    with lock_path.open("rb") as handle:
        lock = tomllib.load(handle)
    for package in lock["package"]:
        if package["name"] == "aiohttp":
            return str(package["version"])
    raise ValueError("The Nexus Agent lockfile does not contain aiohttp.")


@contextmanager
def environment_preparation_lock(paths: _NexusAgentLocalPaths) -> Iterator[bool]:
    """Keep setup processes from modifying the same cache concurrently."""
    with paths.preparation_lock_path.open("a+b") as handle:
        if os.fstat(handle.fileno()).st_size == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if sys.platform == "win32":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in {errno.EACCES, errno.EAGAIN}:
                raise
            yield False
        else:
            yield True
        # Closing the handle releases the OS lock, including after exceptions.


def environment_preparation_running(paths: _NexusAgentLocalPaths) -> bool:
    if not paths.preparation_lock_path.is_file():
        return False
    with environment_preparation_lock(paths) as acquired:
        return not acquired


__all__ = [
    "BRIDGE_PORT_BUSY_EXIT_CODE",
    "BRIDGE_READY_LINE",
    "SESSION_TOKEN_ENV",
    "SESSION_TOKEN_HEADER",
    "environment_preparation_lock",
    "environment_preparation_running",
    "nexus_agent_local_paths",
]
