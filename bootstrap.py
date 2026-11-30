#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 ACGGIT
# SPDX-License-Identifier: Apache-2.0

"""Nexus UI Web developer environment bootstrap."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from typing import NoReturn

BASELINE_PYTHON = (3, 11)
REQUIRED_PYTHON = BASELINE_PYTHON
VENV_DIR = ".venv"


def _print_ok(message: str) -> None:
    print(f"  [OK] {message}")


def _print_warn(message: str) -> None:
    print(f"  [!!] {message}")


def _print_fail(message: str) -> NoReturn:
    print(f"  [FAIL] {message}")
    raise SystemExit(1)


def _format_python(version: tuple[int, int]) -> str:
    major, minor = version
    return f"{major}.{minor}"


def _describe_python_version(*, major: int, minor: int) -> tuple[str, str]:
    current = (major, minor)
    baseline_text = _format_python(BASELINE_PYTHON)
    required_text = _format_python(REQUIRED_PYTHON)
    current_text = _format_python(current)

    if current < REQUIRED_PYTHON:
        return "fail", f"Python >= {required_text} required (found {current_text})"
    if current > BASELINE_PYTHON:
        return (
            "warn",
            f"Python {current_text} found; project baseline is {baseline_text}. "
            "Use Python 3.11 for compatibility-sensitive validation.",
        )
    return "ok", f"Python {current_text} found (matches project baseline {baseline_text})"


def _venv_python() -> str:
    if platform.system() == "Windows":
        return os.path.join(VENV_DIR, "Scripts", "python.exe")
    return os.path.join(VENV_DIR, "bin", "python")


def _dev_command_paths() -> tuple[str, str, str]:
    if platform.system() == "Windows":
        return (
            f"{VENV_DIR}\\Scripts\\python.exe -m pytest",
            f"{VENV_DIR}\\Scripts\\python.exe",
            f"{VENV_DIR}\\Scripts\\python.exe",
        )
    return (
        f"{VENV_DIR}/bin/python3 -m pytest",
        f"{VENV_DIR}/bin/python3",
        f"{VENV_DIR}/bin/python3",
    )


def main() -> int:
    print("Nexus UI Web Developer Environment Bootstrap")
    print("=" * 48)
    print()

    major, minor = sys.version_info[:2]
    version_status, version_message = _describe_python_version(major=major, minor=minor)
    if version_status == "fail":
        _print_fail(version_message)
    if version_status == "warn":
        _print_warn(version_message)
    else:
        _print_ok(version_message)

    uv_path = shutil.which("uv")
    if uv_path is None:
        print()
        if platform.system() == "Windows":
            hint = 'powershell -c "irm https://astral.sh/uv/install.ps1 | iex"'
        else:
            hint = "curl -LsSf https://astral.sh/uv/install.sh | sh"
        _print_fail(f"uv not found. Install it first:\n    {hint}")

    result = subprocess.run(
        [uv_path, "--version"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    uv_description = result.stdout.strip()
    if result.returncode != 0 or not uv_description:
        _print_fail("uv found but failed to report its version")
    _print_ok(f"{uv_description} found")

    baseline_python_arg = f"{BASELINE_PYTHON[0]}.{BASELINE_PYTHON[1]}"
    if os.path.isdir(VENV_DIR):
        _print_warn(f"Virtual environment already exists at {VENV_DIR}, synchronizing")
    else:
        subprocess.run([uv_path, "venv", VENV_DIR, "--python", baseline_python_arg], check=True)
        _print_ok(f"Virtual environment created at {VENV_DIR} (Python {baseline_python_arg})")

    print()
    print("  Synchronizing locked dev dependencies...")
    subprocess.run(
        [
            uv_path,
            "sync",
            "--locked",
            "--group",
            "dev",
            "--no-install-project",
            "--python",
            _venv_python(),
        ],
        check=True,
    )
    _print_ok("Locked dependencies synchronized")

    venv_activate = (
        f"{VENV_DIR}\\Scripts\\activate" if platform.system() == "Windows" else f"source {VENV_DIR}/bin/activate"
    )
    print()
    print("=" * 48)
    print("  Nexus UI Web dev environment is ready!")
    print("=" * 48)
    print()
    print(f"  Activate:     {venv_activate}")
    pytest_path, full_python_path, precise_python_path = _dev_command_paths()
    print(f"  Quick test:   {pytest_path} qa/tests/contracts -q -x")
    print(f"  Full gate:    {full_python_path} qa/gate/verify.py full")
    print(f"  Precise gate: {precise_python_path} qa/gate/verify.py precise --changed-path <path>")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
