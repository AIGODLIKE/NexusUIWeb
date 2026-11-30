"""Blender facts required by the runtime downloader."""

from __future__ import annotations

import sys
from pathlib import Path

from ...runtime.availability.package.file_operations import nearest_existing_parent
from ...runtime_downloader.controller import DownloaderOnlineState
from ...runtime_downloader.diagnostics import redact_detail
from .. import environment


def show_install_failure(*, location: str | None, detail: str | None) -> None:
    bpy = environment.require_bpy_module()
    if detail is not None:
        bpy.context.window_manager.clipboard = redact_detail(detail)
    if location is not None:
        path = nearest_existing_parent(Path(location))
        if path.is_absolute():
            bpy.ops.wm.path_open(filepath=str(path if path.is_dir() else path.parent))


def blender_online_state() -> DownloaderOnlineState:
    bpy = environment.require_bpy_module()
    allowed = bool(getattr(bpy.app, "online_access", True))
    override_forced = bool(getattr(bpy.app, "online_access_override", False))
    return DownloaderOnlineState(allowed=allowed, override_forced=override_forced)


def blender_python_launch() -> tuple[str, ...]:
    bpy = environment.require_bpy_module()
    python_args = getattr(bpy.app, "python_args", ())
    return (sys.executable, *(str(arg) for arg in python_args))


def blender_locale() -> str:
    bpy = environment.require_bpy_module()
    translations = getattr(bpy.app, "translations", None)
    locale = getattr(translations, "locale", "") if translations is not None else ""
    return locale if isinstance(locale, str) else ""


__all__ = ["blender_locale", "blender_online_state", "blender_python_launch"]
