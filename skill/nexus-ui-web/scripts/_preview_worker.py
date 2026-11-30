"""Internal Blender-side worker for the normal Nexus UI Web preview.

This file is called only by preview_blender.py. ``prepare`` persists the
extension in the selected user's normal profile; ``open`` waits for a real
VIEW_3D context after a cold GUI start and invokes the add-on operator.
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

import bpy

_DEFAULT_TIMEOUT = 30.0
_POLL = 0.25


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("prepare", "open"), required=True)
    parser.add_argument("--plugin", required=True)
    parser.add_argument("--plugin-dir", type=Path, required=True)
    parser.add_argument("--module")
    parser.add_argument("--operator")
    parser.add_argument("--out", required=True)
    parser.add_argument("--timeout", type=float, default=_DEFAULT_TIMEOUT)
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    options = parser.parse_args(argv)
    if options.module is None:
        options.module = "bl_ext.user_default." + options.plugin
    if options.mode == "open" and not options.operator:
        parser.error("--mode open requires --operator")
    return options


def _error_payload(exc: BaseException) -> dict:
    payload = {"type": type(exc).__name__, "message": str(exc), "traceback": traceback.format_exc()}
    kind = getattr(exc, "kind", None)
    hint = getattr(exc, "hint", None)
    if kind is not None:
        payload["kind"] = str(kind)
    if hint:
        payload["hint"] = str(hint)
    return payload


def _write(path: str, payload: dict) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as temporary:
            temporary_path = temporary.name
            temporary.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_path, destination)
        temporary_path = None
    finally:
        if temporary_path is not None:
            Path(temporary_path).unlink(missing_ok=True)


def _verify_plugin_source(module: str, directory: Path, *, loaded: bool = False) -> None:
    if loaded:
        origin = getattr(sys.modules.get(module), "__file__", None)
    else:
        spec = importlib.util.find_spec(module)
        origin = spec.origin if spec else None
    expected = directory.resolve(strict=True) / "__init__.py"
    selected = Path(origin) if origin else None
    if selected is None or selected.parent.resolve() / selected.name != expected or not expected.is_file():
        raise RuntimeError(f"Blender selected a different add-on source. Expected {expected}, found {origin}.")


def _enable_state(module: str) -> tuple[bool, bool]:
    import addon_utils

    enabled_in_preferences, enabled_now = addon_utils.check(module)
    return bool(enabled_in_preferences), bool(enabled_now)


def _provider_snapshot(module: str) -> dict:
    try:
        provider = importlib.import_module(module + ".nexus_web.provider")
        return {
            "status": str(provider.provider_start_status()),
            "diagnostics": str(provider.describe_recovery_diagnostics()),
        }
    except Exception as exc:  # noqa: BLE001 - diagnostic only
        return {"error": f"{type(exc).__name__}: {exc}"}


def _latest_user_error(module: str) -> str | None:
    try:
        provider = importlib.import_module(module + ".nexus_web.provider")
        hook = provider.get_current_provider()
        if hook is None:
            return None
        value = hook.call("diagnostics_latest_error")
        return value if isinstance(value, str) else None
    except Exception:  # noqa: BLE001 - best-effort diagnostic only
        return None


def _prepare(options: argparse.Namespace) -> int:
    result = {
        "schema": 1,
        "tool": "nexus-web-preview-worker",
        "mode": "prepare",
        "plugin": options.plugin,
        "module": options.module,
        "pid": os.getpid(),
        "enabled_in_preferences_before": None,
        "enabled_before": None,
        "enabled": False,
        "preferences_saved": False,
        "persistent_enabled": False,
        "error": None,
        "state": "final",
        "verified": False,
    }
    try:
        _verify_plugin_source(options.module, options.plugin_dir)
        enabled_in_preferences_before, enabled_now = _enable_state(options.module)
        result["enabled_in_preferences_before"] = enabled_in_preferences_before
        result["enabled_before"] = enabled_now
        if not enabled_now:
            bpy.ops.preferences.addon_enable(module=options.module)
        _, enabled_now = _enable_state(options.module)
        if not enabled_now:
            raise RuntimeError(
                "The add-on enable operation returned, but Blender did not report the add-on as enabled."
            )
        _verify_plugin_source(options.module, options.plugin_dir, loaded=True)
        result["enabled"] = True
        # addon_enable updates the in-memory preference immediately. Decide
        # whether to save from the state observed before enabling; otherwise a
        # fresh extension can look persistent until Blender cold-starts.
        if not enabled_in_preferences_before:
            bpy.ops.wm.save_userpref()
            result["preferences_saved"] = True
        enabled_in_preferences, enabled_now = _enable_state(options.module)
        result["persistent_enabled"] = bool(enabled_in_preferences and enabled_now)
        if not result["persistent_enabled"]:
            raise RuntimeError("Blender did not add the add-on to the list of add-ons enabled at startup.")
    except Exception as exc:  # noqa: BLE001 - subprocess must persist its diagnostic
        result["error"] = _error_payload(exc)
    result["verified"] = result["error"] is None and result["persistent_enabled"] is True
    _write(options.out, result)
    return 0 if result["error"] is None else 2


def _find_view3d():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                return window, area
    return None, None


def _open(options: argparse.Namespace) -> None:
    import time

    deadline = time.monotonic() + options.timeout
    result = {
        "schema": 1,
        "tool": "nexus-web-preview-worker",
        "mode": "open",
        "plugin": options.plugin,
        "module": options.module,
        "operator": options.operator,
        "pid": os.getpid(),
        "profile_mode": "normal",
        "context_ready": False,
        "enabled": False,
        "enabled_in_preferences": False,
        "persistent_enabled": False,
        "result": None,
        "error": None,
        "provider": None,
        "latest_user_error": None,
        "state": "starting",
        "verified": False,
        "ok": False,
    }
    finished = False

    _write(options.out, result)

    def finish() -> None:
        nonlocal finished
        if finished:
            return
        finished = True
        if result["enabled"]:
            result["provider"] = _provider_snapshot(options.module)
            result["latest_user_error"] = _latest_user_error(options.module)
        result["state"] = "final"
        result["verified"] = (
            result["error"] is None and result["persistent_enabled"] is True and result["result"] is not None
        )
        result["ok"] = result["verified"]
        _write(options.out, result)

    def poll() -> float | None:
        window, area = _find_view3d()
        if window is None:
            if time.monotonic() >= deadline:
                result["error"] = {
                    "type": "Timeout",
                    "message": "Timed out waiting for an available Blender 3D Viewport context.",
                }
                finish()
                return None
            return _POLL

        result["context_ready"] = True
        try:
            _verify_plugin_source(options.module, options.plugin_dir, loaded=True)
            enabled_in_preferences, enabled_now = _enable_state(options.module)
            result["enabled"] = enabled_now
            result["enabled_in_preferences"] = enabled_in_preferences
            result["persistent_enabled"] = bool(enabled_in_preferences and enabled_now)
            if not result["persistent_enabled"]:
                raise RuntimeError(
                    "The add-on did not remain enabled after a normal Blender cold start; "
                    "check the preparation result and startup log."
                )

            provider = _provider_snapshot(options.module)
            result["provider"] = provider
            status = provider.get("status")
            if status == "waiting":
                if time.monotonic() >= deadline:
                    raise TimeoutError("The Nexus UI Web provider did not finish starting within the preview timeout.")
                return _POLL
            if status == "restart_required":
                raise RuntimeError("The Nexus UI Web provider requires Blender to be restarted.")

            group, name = options.operator.rsplit(".", 1)
            operator_group = getattr(bpy.ops, group, None)
            operator = getattr(operator_group, name, None) if operator_group is not None else None
            if operator is None:
                raise LookupError(f"Window-opening operator not found: {options.operator}")
            with bpy.context.temp_override(window=window, area=area):
                outcome = operator()
            result["result"] = str(outcome)
            if "CANCELLED" in outcome:
                raise RuntimeError(
                    "Window-opening operator returned CANCELLED; check the diagnostic and Blender startup log."
                )
        except Exception as exc:  # noqa: BLE001 - visible process must persist the real failure
            result["error"] = _error_payload(exc)
        finish()
        return None

    bpy.app.timers.register(poll, first_interval=0.5, persistent=False)


def main() -> int | None:
    options = _parse_args()
    if options.mode == "prepare":
        return _prepare(options)
    _open(options)
    return None


if __name__ == "__main__":
    exit_code = main()
    if exit_code is not None:
        raise SystemExit(exit_code)
