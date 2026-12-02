"""Runtime package usage leases held by helper lifecycles.

The install lock alone cannot prove that an old package is unused, so every
HelperLifecycle holds one small usage file lease per running helper while it
owns that helper.  Installers probe every lease under the public store and
only proceed when none are alive; stale lease files from crashed processes are
released by the OS and cleaned up by the install transaction.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from ....cef.helper_state import HELPER_STATE_FILE, read_helper_state
from ....cef.process_control import state_process_is_alive
from ....identity.paths import WebHelperDataPaths, runtime_data_root
from .file_lock import SystemFileLock
from .file_operations import filesystem_path
from .public_runtime import (
    PublicRuntimePackageLayout,
    read_current_pointer,
    validate_runtime_install_id,
)

USAGE_DIR_NAME: Final = "usage"
_LEASE_LOCK_SUFFIX: Final = ".lock"
_MAX_LEGACY_SCAN_DEPTH: Final = 12


class UsagePackageConflictError(RuntimeError):
    """The current runtime package changed before the usage lease was taken."""


@dataclass(slots=True)
class RuntimePackageUsageLease:
    """One package occupancy lease held by a helper or maintenance lifecycle."""

    package_id: str
    lease_token: str
    _lock: SystemFileLock

    @property
    def held(self) -> bool:
        """Return whether the underlying file lock is still held."""

        return self._lock.held

    def release(self) -> None:
        """Release the usage lease if held."""

        self._lock.release()


def acquire_runtime_package_usage(
    *,
    layout: PublicRuntimePackageLayout,
    package_root: Path,
    lease_token: str,
    blender_pid: int,
    process_token: str | None,
    runtime_id: str,
) -> RuntimePackageUsageLease | None:
    """Take the usage lease for the current package.

    Returns ``None`` while an installer holds the public install lock (a
    retryable "install in progress" state).  Raises
    ``UsagePackageConflictError`` when the current pointer no longer names the
    package the caller probed.
    """

    install_lock = SystemFileLock(layout.lock_path, write_diagnostics=False)
    if not install_lock.acquire(blocking=False):
        return None
    try:
        return acquire_runtime_package_usage_locked(
            layout=layout,
            package_root=package_root,
            lease_token=lease_token,
            owner_pid=blender_pid,
            process_token=process_token,
            runtime_id=runtime_id,
        )
    finally:
        install_lock.release()


def acquire_runtime_package_usage_locked(
    *,
    layout: PublicRuntimePackageLayout,
    package_root: Path,
    lease_token: str,
    owner_pid: int,
    process_token: str | None,
    runtime_id: str,
) -> RuntimePackageUsageLease:
    """Take an occupancy lease while the caller already holds the install lock."""
    try:
        pointer = read_current_pointer(layout)
    except (OSError, ValueError) as exc:
        raise UsagePackageConflictError(f"current runtime package pointer is unreadable: {exc}") from exc
    current_root = layout.package_root(pointer.package_id)
    if current_root.resolve(strict=False) != filesystem_path(package_root.expanduser()).resolve(strict=False):
        raise UsagePackageConflictError("current runtime package changed before the helper start")
    lock = SystemFileLock(
        _lease_lock_path(layout, pointer.package_id, lease_token),
        diagnostics={"pid": owner_pid, "process_token": process_token, "runtime_id": runtime_id, "schema_version": 1},
    )
    lock.acquire()
    return RuntimePackageUsageLease(package_id=pointer.package_id, lease_token=lease_token, _lock=lock)


def runtime_package_in_use(layout: PublicRuntimePackageLayout) -> bool:
    """Return whether any live usage lease exists for any package in the store."""

    usage_root = layout.root / USAGE_DIR_NAME
    if not usage_root.is_dir():
        return False
    for package_dir in sorted(usage_root.iterdir(), key=lambda path: path.name):
        if package_dir.is_symlink() or not package_dir.is_dir():
            continue
        for entry in sorted(package_dir.iterdir(), key=lambda path: path.name):
            if entry.suffix != _LEASE_LOCK_SUFFIX:
                continue
            if _lease_lock_held(entry):
                return True
    return False


def _is_link_or_reparse(path: Path) -> bool:
    if path.is_symlink():
        return True
    try:
        lstat = os.lstat(path)
    except OSError:
        return False
    reparse_attr = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
    return bool(reparse_attr and (getattr(lstat, "st_file_attributes", 0) & reparse_attr))


def legacy_helper_state_in_use() -> bool:
    """Return whether a live or unverifiable legacy helper persists for pre-lease instances."""

    root = runtime_data_root()
    for folder in ("runtimes", "processes"):
        base = root / folder
        if not base.exists() and not _is_link_or_reparse(base):
            continue
        if _legacy_helper_tree_in_use(base, under_helpers=False, depth=0, ancestors=frozenset()):
            return True
    return False


def _legacy_dir_identity(dir_path: Path, stat_info: os.stat_result) -> str | tuple[int, int]:
    if os.name == "nt" or stat_info.st_ino == 0:
        return os.path.realpath(dir_path).casefold()
    return (stat_info.st_dev, stat_info.st_ino)


def _legacy_state_file_in_use(state_path: Path) -> bool:
    if _is_link_or_reparse(state_path):
        return True
    try:
        state_path.read_bytes()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    state = read_helper_state(_helper_paths_for_state_file(state_path))
    if state is None or state.helper_pid <= 0 or not state.process_token or not state.executable:
        return True
    return state_process_is_alive(state)


def _legacy_entry_in_use(
    entry: Path,
    *,
    parent_name: str,
    under_helpers: bool,
    depth: int,
    ancestors: frozenset[str | tuple[int, int]],
) -> bool:
    is_link = _is_link_or_reparse(entry)
    try:
        entry_stat = os.stat(entry)
    except FileNotFoundError:
        return is_link
    except OSError:
        return True
    if stat.S_ISDIR(entry_stat.st_mode):
        next_under = under_helpers or entry.name.casefold() == "helpers"
        return _legacy_helper_tree_in_use(entry, under_helpers=next_under, depth=depth + 1, ancestors=ancestors)
    if is_link:
        return True
    if under_helpers and parent_name.casefold() == "state" and entry.name.casefold() == HELPER_STATE_FILE:
        return _legacy_state_file_in_use(entry)
    return False


def _legacy_helper_tree_in_use(
    dir_path: Path,
    *,
    under_helpers: bool,
    depth: int,
    ancestors: frozenset[str | tuple[int, int]],
) -> bool:
    if depth > _MAX_LEGACY_SCAN_DEPTH:
        return True
    try:
        stat_info = os.stat(dir_path)
    except OSError:
        return True
    if not stat.S_ISDIR(stat_info.st_mode):
        return True
    dir_id = _legacy_dir_identity(dir_path, stat_info)
    if dir_id in ancestors:
        return True
    next_ancestors = ancestors | {dir_id}
    try:
        entries = sorted(dir_path.iterdir(), key=lambda path: path.name)
    except FileNotFoundError:
        return _is_link_or_reparse(dir_path)
    except OSError:
        return True
    return any(
        _legacy_entry_in_use(
            entry,
            parent_name=dir_path.name,
            under_helpers=under_helpers,
            depth=depth,
            ancestors=next_ancestors,
        )
        for entry in entries
    )


def _lease_lock_path(layout: PublicRuntimePackageLayout, package_id: str, lease_token: str) -> Path:
    return layout.root / USAGE_DIR_NAME / package_id / f"{validate_runtime_install_id(lease_token)}{_LEASE_LOCK_SUFFIX}"


def _lease_lock_held(path: Path) -> bool:
    lock = SystemFileLock(path, write_diagnostics=False)
    try:
        acquired = lock.acquire(blocking=False)
    except OSError:
        return True
    if not acquired:
        return True
    lock.release()
    return False


def _helper_paths_for_state_file(state_path: Path) -> WebHelperDataPaths:
    state_dir = state_path.parent
    root = state_dir.parent
    return WebHelperDataPaths(
        root=root,
        control_dir=root / "control",
        state_dir=state_dir,
        logs_dir=root / "logs",
        crash_dumps_dir=root / "crash_dumps",
        cef_root_dir=root / "cef_root",
    )


__all__ = [
    "USAGE_DIR_NAME",
    "RuntimePackageUsageLease",
    "UsagePackageConflictError",
    "acquire_runtime_package_usage",
    "legacy_helper_state_in_use",
    "runtime_package_in_use",
]
